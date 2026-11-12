import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Column, DateTime, ForeignKey, Numeric, UniqueConstraint
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MonthlySummary(SQLModel, table=True):
    """Snapshot of one month: written by the monthly Celery job or on demand."""

    __tablename__ = "monthly_summaries"
    __table_args__ = (UniqueConstraint("user_id", "year", "month", name="uq_summary_user_month"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True, nullable=False)
    user_id: uuid.UUID = Field(
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    year: int = Field(nullable=False)
    month: int = Field(nullable=False)
    total_income: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    total_expenses: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    monthly_savings: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    cumulative_savings: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    report_generated: bool = Field(default=False, nullable=False)
    created_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
