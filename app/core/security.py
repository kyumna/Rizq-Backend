import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext

from app.core.config import settings

# --- Password hashing ---
# bcrypt is the industry standard — slow by design to resist brute-force.
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# --- JWT ---
def create_access_token(subject: str) -> str:
    """
    Creates a signed JWT.
    subject = user UUID (as string) — this is what we decode later to identify the user.
    exp = expiry timestamp — jwt library rejects expired tokens automatically.
    """
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    # jti = unique token id, lets logout revoke a token before it expires.
    payload = {"sub": subject, "exp": expire, "jti": uuid.uuid4().hex}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token_payload(token: str) -> dict:
    """Decode and verify a JWT, returning the full payload (sub, exp, jti)."""
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    if payload.get("sub") is None:
        raise jwt.InvalidTokenError("Token missing subject")
    return payload


def decode_access_token(token: str) -> str:
    """
    Decodes a JWT and returns the subject (user UUID string).
    Raises jwt.InvalidTokenError if the token is expired or tampered with.
    """
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    sub: str | None = payload.get("sub")
    if sub is None:
        raise jwt.InvalidTokenError("Token missing subject")
    return sub


# --- FastAPI dependency ---
# HTTPBearer reads the "Authorization: Bearer <token>" header automatically.
bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    """
    Dependency injected into protected routes.
    Returns the user UUID string from the token, or raises 401.

    Usage in a route:
        async def my_route(user_id: str = Depends(get_current_user_id)):
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_access_token(credentials.credentials)
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# Keep this around — some utility routes still use it
from fastapi.security import APIKeyHeader as _APIKeyHeader  # noqa: E402
_api_key_header = _APIKeyHeader(name="X-API-Key", auto_error=False)


async def get_api_key(api_key_header: str = Depends(_api_key_header)) -> str:
    if not api_key_header or api_key_header != settings.SECRET_KEY:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API Key")
    return api_key_header
