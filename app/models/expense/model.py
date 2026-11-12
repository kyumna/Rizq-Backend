import uuid
from datetime import date as date_type, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Index, Numeric
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Expense(SQLModel, table=True):
    __tablename__ = "expenses"
    __table_args__ = (Index("ix_expenses_user_date", "user_id", "date"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True, nullable=False)
    user_id: uuid.UUID = Field(
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    amount: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    category: str = Field(max_length=50, nullable=False)
    description: Optional[str] = Field(default=None, nullable=True)
    date: date_type = Field(nullable=False)
    created_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
