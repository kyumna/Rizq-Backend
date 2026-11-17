"""Scheduler hooks. On serverless hosting there is no Celery worker, so a free scheduler
(GitHub Actions, see .github/workflows/jobs.yml) calls these endpoints on a timer.

Disabled (404) unless CRON_SECRET is set. Requests must send `Authorization: Bearer <CRON_SECRET>`.
"""
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.redis import PgKV
from app.schemas.api import ok
from app.services import jobs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal", tags=["internal"])

JOB_NAMES = ("rates", "zakat-due", "monthly-reports", "reminders", "purge")


def require_cron_secret(authorization: str | None = Header(default=None)) -> None:
    if not settings.CRON_SECRET:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    expected = f"Bearer {settings.CRON_SECRET}"
    if not authorization or not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid scheduler credentials")


@router.post("/jobs/{name}", dependencies=[Depends(require_cron_secret)])
async def run_job(name: str, db: AsyncSession = Depends(get_db)):
    if name not in JOB_NAMES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown job. Use one of: {', '.join(JOB_NAMES)}")
    if name == "rates":
        result = await jobs.refresh_rates_job()
    elif name == "zakat-due":
        result = await jobs.check_zakat_due(db)
    elif name == "monthly-reports":
        result = await jobs.generate_monthly_reports(db)
    elif name == "reminders":
        result = await jobs.daily_expense_reminders(db)
    else:
        result = {"demo_users_removed": await jobs.purge_demo_users(db)}
        if not settings.REDIS_URL:
            result["expired_keys_removed"] = await PgKV().purge_expired()
    logger.info("job %s -> %s", name, result)
    return ok(result, f"{name} done")
