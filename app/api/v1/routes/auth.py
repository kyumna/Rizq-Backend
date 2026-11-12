import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user, get_token_payload, revoke_token
from app.core.config import settings
from app.core.db import get_db
from app.core.redis import bump_user_cache, get_redis
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user.model import User
from app.schemas.api import LoginIn, RegisterIn, TokenOut, UserOut, UserUpdate, ok
from app.services import demo as demo_svc
from app.services import zakat as zakat_svc
from app.services.timeutil import user_today

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

LOGIN_MAX_FAILS = 10
LOGIN_WINDOW_SECONDS = 15 * 60


def user_out(user: User) -> UserOut:
    out = UserOut.model_validate(user)
    out.push_enabled = bool(user.push_subscription)
    return out


def token_out(user: User) -> dict:
    return TokenOut(access_token=create_access_token(str(user.id)), user=user_out(user)).model_dump(mode="json")


async def _counter(key: str, window: int) -> int:
    try:
        r = get_redis()
        n = await r.incr(key)
        if n == 1:
            await r.expire(key, window)
        return int(n)
    except Exception:
        return 0  # fail open when Redis is unavailable


@router.post("/register", status_code=201)
async def register(body: RegisterIn, db: AsyncSession = Depends(get_db)):
    exists = (await db.execute(select(User.id).where(User.email == body.email))).first()
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    pw = await asyncio.to_thread(hash_password, body.password)
    user = User(email=body.email, password_hash=pw, full_name=body.full_name.strip())
    db.add(user)
    await db.flush()
    return ok(token_out(user), "Account created")


@router.post("/login")
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    key = f"rizq:loginfail:{body.email}"
    try:
        fails = int(await get_redis().get(key) or 0)
    except Exception:
        fails = 0
    if fails >= LOGIN_MAX_FAILS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a few minutes.")
    user = (await db.execute(select(User).where(User.email == body.email))).scalar_one_or_none()
    valid = False
    if user is not None:
        valid = await asyncio.to_thread(verify_password, body.password, user.password_hash)
    if not valid:
        await _counter(key, LOGIN_WINDOW_SECONDS)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    try:
        await get_redis().delete(key)
    except Exception:
        pass
    return ok(token_out(user), "Signed in")


@router.post("/demo", status_code=201)
async def demo_login(request: Request, db: AsyncSession = Depends(get_db)):
    if not settings.DEMO_ENABLED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Demo accounts are disabled")
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "x")).split(",")[0].strip()
    n = await _counter(f"rizq:demo:{ip}", 3600)
    if n > settings.DEMO_RATE_LIMIT_PER_HOUR:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many demo sessions from your network. Try again later.")
    user = await demo_svc.create_demo_user(db)
    await zakat_svc.evaluate(db, user, user_today(user))
    return ok(token_out(user), "Demo account ready")


@router.post("/logout")
async def logout(payload: dict = Depends(get_token_payload)):
    if payload.get("jti"):
        await revoke_token(payload["jti"], payload.get("exp", 0))
    return ok(None, "Signed out")


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return ok(user_out(user).model_dump(mode="json"))


@router.patch("/me")
async def update_me(body: UserUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)
    paid_on = changes.pop("last_zakat_paid_date", None)
    if paid_on is not None:
        user.last_zakat_paid_date = paid_on.isoformat()
        # A new zakat year counts from the last payment (evaluate() drops it again if
        # wealth is below nisab).
        user.hawl_start_date = paid_on
        user.hawl_broken = False
    for k, v in changes.items():
        if v is None and k not in ("onboarding_complete",):
            continue
        setattr(user, k, v)
    await db.flush()
    await zakat_svc.evaluate(db, user, user_today(user))
    await bump_user_cache(str(user.id))
    return ok(user_out(user).model_dump(mode="json"), "Profile updated")


@router.delete("/me")
async def delete_me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(user)
    await bump_user_cache(str(user.id))
    return ok(None, "Account deleted")
