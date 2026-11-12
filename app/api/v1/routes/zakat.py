import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.core.db import get_db
from app.core.redis import bump_user_cache
from app.models.user.model import User
from app.models.zakat_record.model import ZakatRecord
from app.schemas.api import ZakatPayIn, ZakatRecordOut, ZakatStatus, ok
from app.services import zakat as zakat_svc
from app.services.timeutil import user_today

router = APIRouter(prefix="/zakat", tags=["zakat"])


def status_json(data: dict) -> dict:
    return ZakatStatus.model_validate(data).model_dump(mode="json")


@router.get("/status")
async def zakat_status(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    data = await zakat_svc.status(db, user, user_today(user))
    return ok(status_json(data))


@router.get("/due")
async def zakat_due(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The unpaid obligation, if a hawl has completed."""
    await zakat_svc.evaluate(db, user, user_today(user))
    rec = await zakat_svc.pending_record(db, user.id)
    return ok(ZakatRecordOut.model_validate(rec).model_dump(mode="json") if rec else None)


@router.post("/evaluate")
async def zakat_evaluate(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Force a hawl check now (the daily job does this automatically)."""
    created = await zakat_svc.evaluate(db, user, user_today(user))
    await bump_user_cache(str(user.id))
    return ok(ZakatRecordOut.model_validate(created).model_dump(mode="json") if created else None)


@router.get("/records")
async def zakat_records(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(ZakatRecord).where(ZakatRecord.user_id == user.id).order_by(ZakatRecord.zakat_due_date.desc())
        )
    ).scalars().all()
    return ok([ZakatRecordOut.model_validate(r).model_dump(mode="json") for r in rows])


@router.post("/records/{record_id}/pay")
async def pay_record(
    record_id: uuid.UUID, body: ZakatPayIn | None = None,
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    rec = (
        await db.execute(select(ZakatRecord).where(ZakatRecord.id == record_id, ZakatRecord.user_id == user.id))
    ).scalar_one_or_none()
    if rec is None:
        raise HTTPException(404, "Zakat record not found")
    if rec.paid:
        raise HTTPException(409, "This zakat has already been marked as paid")
    body = body or ZakatPayIn()
    await zakat_svc.mark_paid(db, user, rec, body.paid_amount, body.paid_date or user_today(user))
    await bump_user_cache(str(user.id))
    return ok(ZakatRecordOut.model_validate(rec).model_dump(mode="json"), "Zakat marked as paid")
