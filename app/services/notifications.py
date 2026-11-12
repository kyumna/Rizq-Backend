"""Web Push (VAPID) delivery."""
import asyncio
import json
import logging

from pywebpush import WebPushException, webpush
from py_vapid import Vapid02
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.user.model import User

logger = logging.getLogger(__name__)


def push_configured() -> bool:
    return bool(settings.VAPID_PRIVATE_KEY and settings.VAPID_PUBLIC_KEY)


def _vapid() -> Vapid02:
    return Vapid02.from_raw(settings.VAPID_PRIVATE_KEY.encode())


def _send_blocking(subscription: dict, payload: dict) -> None:
    webpush(
        subscription_info=subscription,
        data=json.dumps(payload),
        vapid_private_key=_vapid(),
        vapid_claims={"sub": f"mailto:{settings.VAPID_CLAIMS_EMAIL}"},
        ttl=60 * 60 * 12,
        timeout=10,
    )


async def send_push(
    db: AsyncSession, user: User, title: str, body: str, url: str = "/dashboard", tag: str = "rizq"
) -> bool:
    """Send one notification. Returns True if the push service accepted it.
    A 404/410 from the push service means the subscription is dead, so it is removed."""
    if not push_configured() or not user.push_subscription:
        return False
    payload = {"title": title, "body": body, "url": url, "tag": tag}
    try:
        await asyncio.to_thread(_send_blocking, dict(user.push_subscription), payload)
        return True
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):
            user.push_subscription = None
            await db.flush()
            logger.info("removed expired push subscription for %s", user.id)
        else:
            logger.warning("push failed (%s): %s", status, exc)
        return False
    except Exception as exc:  # network errors, bad keys
        logger.warning("push error: %s", exc)
        return False
