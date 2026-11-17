from sqlmodel import SQLModel  # noqa: F401

# Import every table model here so SQLModel.metadata knows about all tables.
# Alembic's env.py imports this module, so anything registered here
# will be picked up for autogenerate migrations.
from app.models.user.model import User  # noqa: F401
from app.models.expense.model import Expense  # noqa: F401
from app.models.income.model import Income  # noqa: F401
from app.models.monthly_summary.model import MonthlySummary  # noqa: F401
from app.models.zakat_record.model import ZakatRecord  # noqa: F401
from app.models.kv.model import KVEntry  # noqa: F401
