import logging
import uuid
from datetime import datetime, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.redis import get_redis
from app.core.security import decode_token_payload
from app.models.user.model import User

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


def _unauth(msg: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, msg, headers={"WWW-Authenticate": "Bearer"})


async def revoke_token(jti: str, exp: int) -> None:
    ttl = max(int(exp - datetime.now(timezone.utc).timestamp()), 1)
    try:
        await get_redis().set(f"rizq:revoked:{jti}", "1", ex=ttl)
    except Exception as exc:
        logger.warning("could not revoke token (redis down): %s", exc)


async def is_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    try:
        return bool(await get_redis().exists(f"rizq:revoked:{jti}"))
    except Exception:
        return False  # fail open: Redis is a cache, JWT expiry still protects us


async def get_token_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict:
    if credentials is None:
        raise _unauth()
    try:
        payload = decode_token_payload(credentials.credentials)
    except jwt.InvalidTokenError:
        raise _unauth("Invalid or expired token")
    if await is_revoked(payload.get("jti")):
        raise _unauth("Session has ended, please sign in again")
    return payload


async def get_current_user(
    payload: dict = Depends(get_token_payload),
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        uid = uuid.UUID(payload["sub"])
    except (ValueError, KeyError):
        raise _unauth("Invalid token")
    user = await db.get(User, uid)
    if user is None:
        raise _unauth("Account no longer exists")
    return user
