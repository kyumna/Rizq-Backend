import asyncio
import logging

from app.core.db import task_session
from app.core.redis import close_redis
from app.services import jobs

from .celery_config import celery

logger = logging.getLogger(__name__)


def run(coro_fn):
    """Run an async job in its own event loop, with a fresh DB engine and Redis client."""
    async def runner():
        try:
            return await coro_fn()
        finally:
            await close_redis()

    return asyncio.run(runner())


@celery.task(name="_celery.tasks.fetch_nisab_rates", autoretry_for=(Exception,), retry_backoff=60, max_retries=3)
def fetch_nisab_rates():
    return run(jobs.refresh_rates_job)


@celery.task(name="_celery.tasks.check_zakat_due")
def check_zakat_due():
    async def go():
        async with task_session() as db:
            return await jobs.check_zakat_due(db)
    result = run(go)
    logger.info("check_zakat_due %s", result)
    return result


@celery.task(name="_celery.tasks.generate_monthly_reports")
def generate_monthly_reports():
    async def go():
        async with task_session() as db:
            return await jobs.generate_monthly_reports(db)
    result = run(go)
    logger.info("generate_monthly_reports %s", result)
    return result


@celery.task(name="_celery.tasks.daily_expense_reminder")
def daily_expense_reminder():
    async def go():
        async with task_session() as db:
            return await jobs.daily_expense_reminders(db)
    return run(go)


@celery.task(name="_celery.tasks.purge_demo_users")
def purge_demo_users():
    async def go():
        async with task_session() as db:
            return await jobs.purge_demo_users(db)
    n = run(go)
    logger.info("purged %s demo users", n)
    return n
