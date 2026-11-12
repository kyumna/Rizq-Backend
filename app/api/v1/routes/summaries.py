import calendar
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.core.db import get_db
from app.core.redis import bump_user_cache, user_cached
from app.models.expense.model import Expense
from app.models.income.model import Income
from app.models.monthly_summary.model import MonthlySummary
from app.models.user.model import User
from app.schemas.api import SummaryOut, ok
from app.services import reports as reports_svc
from app.services import savings as savings_svc
from app.services import zakat as zakat_svc
from app.services.timeutil import user_today

router = APIRouter(tags=["summaries"])


class GenerateIn(BaseModel):
    year: Optional[int] = Field(default=None, ge=2000, le=2100)
    month: Optional[int] = Field(default=None, ge=1, le=12)


def _check_not_future(user: User, year: int, month: int) -> None:
    t = user_today(user)
    if (year, month) > (t.year, t.month):
        raise HTTPException(400, "That month has not started yet")


@router.get("/summaries")
async def list_summaries(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(MonthlySummary).where(MonthlySummary.user_id == user.id)
            .order_by(MonthlySummary.year.desc(), MonthlySummary.month.desc()).limit(36)
        )
    ).scalars().all()
    return ok([SummaryOut.model_validate(r).model_dump(mode="json") for r in rows])


@router.get("/summaries/{year}/{month}")
async def get_summary(
    year: int = Path(ge=2000, le=2100), month: int = Path(ge=1, le=12),
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    _check_not_future(user, year, month)

    async def build():
        data = await savings_svc.compute_month(db, user, year, month)
        start, end = savings_svc.month_bounds(year, month)
        data["categories"] = await savings_svc.category_breakdown(db, user.id, start, end)
        return data

    return ok(await user_cached(str(user.id), f"summary:{year}-{month}", 600, build))


@router.post("/summaries/generate", status_code=201)
async def generate_summary(
    body: GenerateIn | None = None, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    t = user_today(user)
    year = (body.year if body and body.year else t.year)
    month = (body.month if body and body.month else t.month)
    _check_not_future(user, year, month)
    row = await savings_svc.upsert_summary(db, user, year, month)
    await bump_user_cache(str(user.id))
    return ok(SummaryOut.model_validate(row).model_dump(mode="json"), "Summary generated")


@router.get("/reports/{year}/{month}/pdf")
async def monthly_report_pdf(
    year: int = Path(ge=2000, le=2100), month: int = Path(ge=1, le=12),
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    _check_not_future(user, year, month)
    pdf = await build_report_bytes(db, user, year, month)
    row = await savings_svc.upsert_summary(db, user, year, month)
    row.report_generated = True
    name = f"rizq-report-{year}-{month:02d}.pdf"
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"},
    )


async def build_report_bytes(db: AsyncSession, user: User, year: int, month: int) -> bytes:
    import asyncio

    start, end = savings_svc.month_bounds(year, month)
    summary = await savings_svc.compute_month(db, user, year, month)
    breakdown = await savings_svc.category_breakdown(db, user.id, start, end)
    exps = (
        await db.execute(
            select(Expense).where(Expense.user_id == user.id, Expense.date >= start, Expense.date <= end)
            .order_by(Expense.date)
        )
    ).scalars().all()
    incs = (
        await db.execute(
            select(Income).where(Income.user_id == user.id, Income.date >= start, Income.date <= end)
            .order_by(Income.date)
        )
    ).scalars().all()
    z = await zakat_svc.status(db, user, user_today(user))
    z = {k: v for k, v in z.items() if k != "pending_record"}
    return await asyncio.to_thread(reports_svc.build_monthly_pdf, user, summary, breakdown, exps, incs, z)
