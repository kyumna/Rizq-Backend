from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.core.config import settings
from app.core.db import get_db
from app.models.user.model import User
from app.schemas.api import PushSubscriptionIn, ok
from app.services import notifications as notif_svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("/vapid-key")
async def vapid_key():
    """Public key the browser needs for PushManager.subscribe()."""
    return ok({"public_key": settings.VAPID_PUBLIC_KEY or None, "enabled": notif_svc.push_configured()})


@router.post("/subscribe", status_code=201)
async def subscribe(body: PushSubscriptionIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    user.push_subscription = body.model_dump(exclude_none=True)
    await db.flush()
    return ok({"push_enabled": True}, "Notifications enabled")


@router.delete("/subscribe")
async def unsubscribe(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    user.push_subscription = None
    await db.flush()
    return ok({"push_enabled": False}, "Notifications disabled")


@router.post("/test")
async def test_push(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not notif_svc.push_configured():
        raise HTTPException(503, "Push notifications are not configured on the server")
    if not user.push_subscription:
        raise HTTPException(400, "Enable notifications on this device first")
    sent = await notif_svc.send_push(db, user, "Rizq", "Notifications are working. Barakah in your savings!", "/dashboard", "test")
    if not sent:
        # Returned (not raised) so a dead subscription removed by send_push is still committed.
        return JSONResponse(
            status_code=502,
            content={"success": False, "message": "The push service rejected the message. Try enabling notifications again.", "data": None},
        )
    return ok({"sent": True}, "Test notification sent")
