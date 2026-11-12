"""Savings maths: totals, monthly summaries and the dashboard aggregate."""
import calendar
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.expense.model import Expense
from app.models.income.model import Income
from app.models.monthly_summary.model import MonthlySummary
from app.models.user.model import User


def f(v) -> float:
    return float(v or 0)


def month_bounds(year: int, month: int) -> tuple[date, date]:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


async def sum_range(
    db: AsyncSession, model, user_id: uuid.UUID, start: date | None = None, end: date | None = None
) -> Decimal:
    q = select(func.coalesce(func.sum(model.amount), 0)).where(model.user_id == user_id)
    if start:
        q = q.where(model.date >= start)
    if end:
        q = q.where(model.date <= end)
    return (await db.execute(q)).scalar_one()


async def cumulative_savings(db: AsyncSession, user: User, up_to: date | None = None) -> float:
    inc = await sum_range(db, Income, user.id, end=up_to)
    exp = await sum_range(db, Expense, user.id, end=up_to)
    return round(user.initial_savings + f(inc) - f(exp), 2)


async def compute_month(db: AsyncSession, user: User, year: int, month: int) -> dict:
    start, end = month_bounds(year, month)
    inc = f(await sum_range(db, Income, user.id, start, end))
    exp = f(await sum_range(db, Expense, user.id, start, end))
    return {
        "year": year,
        "month": month,
        "total_income": round(inc, 2),
        "total_expenses": round(exp, 2),
        "monthly_savings": round(inc - exp, 2),
        "cumulative_savings": await cumulative_savings(db, user, end),
    }


async def upsert_summary(db: AsyncSession, user: User, year: int, month: int) -> MonthlySummary:
    data = await compute_month(db, user, year, month)
    row = (
        await db.execute(
            select(MonthlySummary).where(
                MonthlySummary.user_id == user.id,
                MonthlySummary.year == year,
                MonthlySummary.month == month,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = MonthlySummary(user_id=user.id, **{k: Decimal(str(v)) if isinstance(v, float) else v for k, v in data.items()})
        db.add(row)
    else:
        for k in ("total_income", "total_expenses", "monthly_savings", "cumulative_savings"):
            setattr(row, k, Decimal(str(data[k])))
    await db.flush()
    return row


async def category_breakdown(db: AsyncSession, user_id: uuid.UUID, start: date, end: date) -> list[dict]:
    rows = (
        await db.execute(
            select(Expense.category, func.sum(Expense.amount))
            .where(Expense.user_id == user_id, Expense.date >= start, Expense.date <= end)
            .group_by(Expense.category)
            .order_by(func.sum(Expense.amount).desc())
        )
    ).all()
    return [{"category": c, "amount": f(a)} for c, a in rows]


async def monthly_history(db: AsyncSession, user: User, months: int = 6, today: date | None = None) -> list[dict]:
    """Last N calendar months (oldest first), computed live so the chart is always current."""
    today = today or date.today()
    y, m = today.year, today.month
    keys = []
    for _ in range(months):
        keys.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    keys.reverse()
    out = []
    for (yy, mm) in keys:
        d = await compute_month(db, user, yy, mm)
        out.append(d)
    return out


async def recent_transactions(db: AsyncSession, user_id: uuid.UUID, limit: int = 8) -> list[dict]:
    exps = (
        await db.execute(
            select(Expense).where(Expense.user_id == user_id)
            .order_by(Expense.date.desc(), Expense.created_at.desc()).limit(limit)
        )
    ).scalars().all()
    incs = (
        await db.execute(
            select(Income).where(Income.user_id == user_id)
            .order_by(Income.date.desc(), Income.created_at.desc()).limit(limit)
        )
    ).scalars().all()
    items = [
        {"id": str(e.id), "type": "expense", "amount": f(e.amount), "category": e.category,
         "description": e.description, "date": e.date.isoformat(), "_c": e.created_at}
        for e in exps
    ] + [
        {"id": str(i.id), "type": "income", "amount": f(i.amount), "category": i.source,
         "description": i.description, "date": i.date.isoformat(), "_c": i.created_at}
        for i in incs
    ]
    items.sort(key=lambda x: (x["date"], x["_c"]), reverse=True)
    for it in items:
        it.pop("_c")
    return items[:limit]


async def has_income_this_month(db: AsyncSession, user_id: uuid.UUID, today: date) -> bool:
    start, end = month_bounds(today.year, today.month)
    return f(await sum_range(db, Income, user_id, start, end)) > 0


async def logged_expense_on(db: AsyncSession, user_id: uuid.UUID, day: date) -> bool:
    n = (
        await db.execute(
            select(func.count()).select_from(Expense).where(Expense.user_id == user_id, Expense.date == day)
        )
    ).scalar_one()
    return n > 0
