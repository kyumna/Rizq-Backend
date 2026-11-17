from fastapi import APIRouter

from app.api.v1.routes import auth, dashboard, internal, notifications, summaries, transactions, zakat

v1_router = APIRouter()
v1_router.include_router(auth.router)
v1_router.include_router(transactions.expenses_router)
v1_router.include_router(transactions.incomes_router)
v1_router.include_router(summaries.router)
v1_router.include_router(zakat.router)
v1_router.include_router(notifications.router)
v1_router.include_router(dashboard.router)
v1_router.include_router(internal.router)
