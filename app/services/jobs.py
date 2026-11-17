"""Background job logic. Pure async functions taking a session, so Celery tasks stay thin
and tests can call them directly."""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import bump_user_cache, get_redis
from app.models.user.model import User
from app.services import notifications as notif
from app.services import savings as savings_svc
from app.services import zakat as zakat_svc
from app.services.timeutil import user_today

logger = logging.getLogger(__name__)

MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]


async def _once(key: str, ttl: int) -> bool:
    """True the first time `key` is seen within ttl. Falls back to True if Redis is down."""
    try:
        return bool(await get_redis().set(key, "1", nx=True, ex=ttl))
    except Exception:
        return True


async def _active_users(db: AsyncSession) -> list[User]:
    return list(
        (
            await db.execute(select(User).where(User.onboarding_complete.is_(True), User.is_demo.is_(False)))
        ).scalars().all()
    )


async def check_zakat_due(db: AsyncSession) -> dict:
    """Daily: advance every user's hawl, create due obligations and send push alerts."""
    stats = {"users": 0, "due_created": 0, "hawl_started": 0, "reminders": 0}
    for user in await _active_users(db):
        stats["users"] += 1
        try:
            async with db.begin_nested():
                today = user_today(user)
                had_hawl = user.hawl_start_date is not None
                created = await zakat_svc.evaluate(db, user, today)
                if created is not None:
                    stats["due_created"] += 1
                    await bump_user_cache(str(user.id))
                    if await _once(f"rizq:push:zakatdue:{created.id}", 86400 * 30):
                        await notif.send_push(
                            db, user, "Your zakat is due",
                            f"Your hawl is complete. Estimated zakat: {user.currency} {float(created.zakat_amount):,.0f}.",
                            "/zakat", "zakat-due",
                        )
                elif user.hawl_start_date and not had_hawl:
                    stats["hawl_started"] += 1
                    await bump_user_cache(str(user.id))
                    if await _once(f"rizq:push:hawl:{user.id}:{user.hawl_start_date}", 86400 * 400):
                        await notif.send_push(
                            db, user, "Your savings reached nisab",
                            "Your zakat year has begun. Rizq will remind you when it completes.", "/zakat", "hawl-start",
                        )
                elif user.hawl_start_date:
                    remaining = (user.hawl_start_date + timedelta(days=settings.HAWL_DAYS) - today).days
                    if remaining in (30, 7, 1):
                        if await _once(f"rizq:push:zakatsoon:{user.id}:{user.hawl_start_date}:{remaining}", 86400 * 3):
                            stats["reminders"] += 1
                            await notif.send_push(
                                db, user, "Zakat coming up",
                                f"Your hawl completes in {remaining} day{'s' if remaining != 1 else ''}.", "/zakat", "zakat-soon",
                            )
        except Exception:
            logger.exception("check_zakat_due failed for user %s", user.id)
    return stats


async def generate_monthly_reports(db: AsyncSession, now: datetime | None = None) -> dict:
    """Monthly: snapshot last month for each user and tell them the report is ready."""
    stats = {"users": 0, "summaries": 0, "notified": 0}
    for user in await _active_users(db):
        stats["users"] += 1
        try:
            async with db.begin_nested():
                today = user_today(user) if now is None else now.astimezone(ZoneInfo(user.timezone)).date()
                last_month_end = today.replace(day=1) - timedelta(days=1)
                year, month = last_month_end.year, last_month_end.month
                row = await savings_svc.upsert_summary(db, user, year, month)
                stats["summaries"] += 1
                if await _once(f"rizq:push:report:{user.id}:{year}-{month}", 86400 * 40):
                    row.report_generated = True
                    ok = await notif.send_push(
                        db, user, f"Your {MONTH_NAMES[month]} report is ready",
                        f"You saved {user.currency} {float(row.monthly_savings):,.0f} last month. Tap to view and download it.",
                        "/reports", "monthly-report",
                    )
                    stats["notified"] += int(ok)
        except Exception:
            logger.exception("monthly report failed for user %s", user.id)
    return stats


async def daily_expense_reminders(db: AsyncSession, now_utc: datetime | None = None) -> dict:
    """Nudge users once a day, from their local reminder time, if they haven't logged today.
    Safe to run every minute (Celery) or every few minutes (GitHub Actions)."""
    now_utc = now_utc or datetime.now(timezone.utc)
    users = (
        await db.execute(
            select(User).where(
                User.reminder_enabled.is_(True),
                User.push_subscription.is_not(None),
                User.onboarding_complete.is_(True),
            )
        )
    ).scalars().all()
    sent = 0
    for user in users:
        try:
            local = now_utc.astimezone(ZoneInfo(user.timezone))
        except Exception:
            continue
        try:
            rh, rm = (int(x) for x in user.reminder_time.split(":"))
        except Exception:
            continue
        late = (local.hour * 60 + local.minute - (rh * 60 + rm)) % 1440
        if late >= settings.REMINDER_WINDOW_MINUTES:
            continue
        day = local.date()
        if await savings_svc.logged_expense_on(db, user.id, day):
            continue
        if not await _once(f"rizq:push:daily:{user.id}:{day}", 86400 * 2):
            continue
        ok = await notif.send_push(
            db, user, "Log today's spending",
            "A minute now keeps your savings and zakat numbers accurate.", "/entry", "daily-reminder",
        )
        sent += int(ok)
    return {"considered": len(users), "sent": sent}


async def purge_demo_users(db: AsyncSession, now: datetime | None = None) -> int:
    cutoff = (now or datetime.utcnow()) - timedelta(hours=settings.DEMO_TTL_HOURS)
    res = await db.execute(delete(User).where(User.is_demo.is_(True), User.created_at < cutoff))
    return res.rowcount or 0


async def refresh_rates_job() -> dict:
    from app.services import rates

    r = await rates.refresh_rates()
    return {"source": r["source"], "gold": r["gold_usd_per_gram"], "silver": r["silver_usd_per_gram"]}
