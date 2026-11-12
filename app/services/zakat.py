"""Zakat logic: nisab, hawl (zakat year) tracking and obligation records.

Rules implemented:
  * wealth = cumulative savings + other zakatable assets
  * nisab  = 87.48 g gold (or 612.36 g silver) x live price, in the user's currency
  * the hawl starts the day wealth is first at or above nisab
  * if wealth drops below nisab, the hawl is broken and restarts only once wealth recovers
  * after HAWL_DAYS (354, one lunar year) with wealth still above nisab, zakat of 2.5% is due
  * paying zakat starts a new hawl on the payment date
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.user.model import User
from app.models.zakat_record.model import ZakatRecord
from app.services import rates as rates_svc
from app.services.savings import cumulative_savings


def d(v: float | Decimal) -> Decimal:
    return Decimal(str(round(float(v), 2)))


def zakat_amount(wealth: float) -> float:
    return round(wealth * settings.ZAKAT_RATE_PERCENT / 100.0, 2)


async def current_wealth(db: AsyncSession, user: User) -> float:
    return round(await cumulative_savings(db, user) + user.zakatable_assets, 2)


async def pending_record(db: AsyncSession, user_id: uuid.UUID) -> ZakatRecord | None:
    return (
        await db.execute(
            select(ZakatRecord)
            .where(ZakatRecord.user_id == user_id, ZakatRecord.paid.is_(False))
            .order_by(ZakatRecord.zakat_due_date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def evaluate(db: AsyncSession, user: User, today: date | None = None) -> ZakatRecord | None:
    """Advance the hawl state machine. Idempotent; safe to call on every read and from the
    daily job. Returns a newly created ZakatRecord, or None."""
    today = today or date.today()
    rates = await rates_svc.get_rates()
    nisab = rates_svc.nisab_value(user.nisab_standard, user.currency, rates)
    wealth = await current_wealth(db, user)
    before = (user.hawl_start_date, user.hawl_broken)

    if wealth >= nisab and nisab > 0:
        if user.hawl_start_date is None:
            # An unpaid obligation means the hawl is waiting on payment; do not restart it.
            if await pending_record(db, user.id) is None:
                user.hawl_start_date = today
                user.hawl_broken = False
        else:
            user.hawl_broken = False
    else:
        # Below nisab: the hawl is broken. Pending (already due) obligations stay owed.
        if user.hawl_start_date is not None:
            user.hawl_start_date = None
            user.hawl_broken = True

    created: ZakatRecord | None = None
    if user.hawl_start_date is not None:
        due_date = user.hawl_start_date + timedelta(days=settings.HAWL_DAYS)
        if today >= due_date:
            exists = (
                await db.execute(
                    select(ZakatRecord).where(
                        ZakatRecord.user_id == user.id,
                        ZakatRecord.hawl_start_date == user.hawl_start_date,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                created = ZakatRecord(
                    user_id=user.id,
                    hawl_start_date=user.hawl_start_date,
                    zakat_due_date=due_date,
                    savings_at_hawl=d(wealth),
                    nisab_value_at_hawl=d(nisab),
                    zakat_amount=d(zakat_amount(wealth)),
                )
                db.add(created)
            # The hawl is complete either way; it restarts when this record is paid.
            user.hawl_start_date = None
    if created is not None or (user.hawl_start_date, user.hawl_broken) != before:
        # Only write when something changed, so read endpoints don't take row locks needlessly.
        user.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        await db.flush()
    return created


async def status(db: AsyncSession, user: User, today: date | None = None) -> dict:
    today = today or date.today()
    await evaluate(db, user, today)
    rates = await rates_svc.get_rates()
    nisab = rates_svc.nisab_value(user.nisab_standard, user.currency, rates)
    wealth = await current_wealth(db, user)
    pending = await pending_record(db, user.id)

    start = user.hawl_start_date
    due_date = start + timedelta(days=settings.HAWL_DAYS) if start else None
    elapsed = (today - start).days if start else 0
    remaining = max((due_date - today).days, 0) if due_date else None
    progress = min(elapsed / settings.HAWL_DAYS, 1.0) if start else 0.0
    if pending is not None:
        progress, remaining = 1.0, 0
    return {
        "nisab_standard": user.nisab_standard,
        "nisab_value": nisab,
        "wealth": wealth,
        "above_nisab": wealth >= nisab,
        "hawl_start_date": start,
        "hawl_due_date": due_date or (pending.zakat_due_date if pending else None),
        "days_elapsed": elapsed if pending is None else settings.HAWL_DAYS,
        "days_remaining": remaining,
        "hawl_days": settings.HAWL_DAYS,
        "progress": round(progress, 4),
        "zakat_estimate": float(pending.zakat_amount) if pending else zakat_amount(wealth),
        "due": pending is not None,
        "pending_record": pending,
        "gold_price_per_gram": round(rates_svc.to_currency(rates["gold_usd_per_gram"], user.currency, rates), 2),
        "silver_price_per_gram": round(rates_svc.to_currency(rates["silver_usd_per_gram"], user.currency, rates), 2),
        "rates_source": rates.get("source", "fallback"),
    }


async def mark_paid(
    db: AsyncSession, user: User, record: ZakatRecord, paid_amount: Decimal | None, paid_date: date | None
) -> ZakatRecord:
    paid_date = paid_date or date.today()
    record.paid = True
    record.paid_date = paid_date
    record.paid_amount = paid_amount if paid_amount is not None else record.zakat_amount
    user.last_zakat_paid_date = paid_date.isoformat()
    user.last_zakat_paid_amount = float(record.paid_amount)
    # A new hawl begins on the day zakat is paid (if wealth is still at/above nisab).
    user.hawl_start_date = None
    await db.flush()
    await evaluate(db, user, paid_date)
    return record
