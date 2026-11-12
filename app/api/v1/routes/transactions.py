"""Expenses and incomes share identical CRUD, so both routers come from one factory."""
import uuid
from datetime import date
from typing import Type

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.core.db import get_db
from app.core.redis import bump_user_cache
from app.models.expense.model import Expense
from app.models.income.model import Income
from app.models.user.model import User
from app.schemas.api import (
    ExpenseIn, ExpenseOut, ExpenseUpdate, IncomeIn, IncomeOut, IncomeUpdate, Page, ok,
)
from app.services import zakat as zakat_svc
from app.services.savings import month_bounds, f
from app.services.timeutil import user_today


async def after_write(db: AsyncSession, user: User) -> None:
    await zakat_svc.evaluate(db, user, user_today(user))
    await bump_user_cache(str(user.id))


def build_router(prefix: str, tag: str, Model, In, Upd, Out, kind_field: str) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=[tag])

    async def owned(db: AsyncSession, user: User, item_id: uuid.UUID):
        row = (
            await db.execute(select(Model).where(Model.id == item_id, Model.user_id == user.id))
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, f"{tag.rstrip('s').capitalize()} not found")
        return row

    @router.get("")
    async def list_items(
        month: int | None = Query(default=None, ge=1, le=12),
        year: int | None = Query(default=None, ge=2000, le=2100),
        category: str | None = Query(default=None, max_length=50),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ):
        if month is not None and year is None:
            year = user_today(user).year
        conds = [Model.user_id == user.id]
        if year is not None and month is not None:
            start, end = month_bounds(year, month)
            conds += [Model.date >= start, Model.date <= end]
        elif year is not None:
            conds += [Model.date >= date(year, 1, 1), Model.date <= date(year, 12, 31)]
        if category:
            conds.append(getattr(Model, kind_field) == category)
        total = (await db.execute(select(func.count()).select_from(Model).where(*conds))).scalar_one()
        total_amount = (await db.execute(select(func.coalesce(func.sum(Model.amount), 0)).where(*conds))).scalar_one()
        rows = (
            await db.execute(
                select(Model).where(*conds)
                .order_by(Model.date.desc(), Model.created_at.desc())
                .offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        payload = Page[Out](
            items=[Out.model_validate(r) for r in rows], total=total, page=page, page_size=page_size
        ).model_dump(mode="json")
        payload["total_amount"] = f(total_amount)
        return ok(payload)

    @router.post("", status_code=201)
    async def create_item(body: In, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
        row = Model(user_id=user.id, **body.model_dump())
        db.add(row)
        await db.flush()
        await after_write(db, user)
        return ok(Out.model_validate(row).model_dump(mode="json"), "Saved")

    @router.get("/{item_id}")
    async def get_item(item_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
        return ok(Out.model_validate(await owned(db, user, item_id)).model_dump(mode="json"))

    @router.patch("/{item_id}")
    async def update_item(
        item_id: uuid.UUID, body: Upd, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
    ):
        row = await owned(db, user, item_id)
        for k, v in body.model_dump(exclude_unset=True).items():
            if v is None and k != "description":
                continue
            setattr(row, k, v)
        await db.flush()
        await after_write(db, user)
        return ok(Out.model_validate(row).model_dump(mode="json"), "Updated")

    @router.delete("/{item_id}")
    async def delete_item(item_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
        row = await owned(db, user, item_id)
        await db.delete(row)
        await db.flush()
        await after_write(db, user)
        return ok(None, "Deleted")

    return router


expenses_router = build_router("/expenses", "expenses", Expense, ExpenseIn, ExpenseUpdate, ExpenseOut, "category")
incomes_router = build_router("/incomes", "incomes", Income, IncomeIn, IncomeUpdate, IncomeOut, "source")
