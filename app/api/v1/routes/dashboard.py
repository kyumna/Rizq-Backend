from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.api.v1.routes.auth import user_out
from app.api.v1.routes.zakat import status_json
from app.core.db import get_db
from app.core.redis import user_cached
from app.models.user.model import User
from app.schemas.api import ok
from app.services import savings as savings_svc
from app.services import zakat as zakat_svc
from app.services.timeutil import user_today

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    today = user_today(user)

    async def build():
        month = await savings_svc.compute_month(db, user, today.year, today.month)
        start, end = savings_svc.month_bounds(today.year, today.month)
        z = await zakat_svc.status(db, user, today)
        return {
            "month": month,
            "cumulative_savings": await savings_svc.cumulative_savings(db, user),
            "categories": await savings_svc.category_breakdown(db, user.id, start, end),
            "history": await savings_svc.monthly_history(db, user, 6, today),
            "recent": await savings_svc.recent_transactions(db, user.id, 8),
            "logged_today": await savings_svc.logged_expense_on(db, user.id, today),
            "has_income_this_month": await savings_svc.has_income_this_month(db, user.id, today),
            "zakat": status_json(z),
        }

    data = await user_cached(str(user.id), "dashboard", 120, build)
    data = {**data, "today": today.isoformat(), "user": user_out(user).model_dump(mode="json")}
    return ok(data)
