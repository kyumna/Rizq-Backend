import uuid
from datetime import date as date_type, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import Column, DateTime, ForeignKey, Numeric, UniqueConstraint
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ZakatRecord(SQLModel, table=True):
    """One zakat obligation (one completed hawl)."""

    __tablename__ = "zakat_records"
    __table_args__ = (
        UniqueConstraint("user_id", "hawl_start_date", name="uq_zakat_user_hawl"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True, nullable=False)
    user_id: uuid.UUID = Field(
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
        )
    )
    hawl_start_date: date_type = Field(nullable=False)
    zakat_due_date: date_type = Field(nullable=False)
    savings_at_hawl: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    nisab_value_at_hawl: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    zakat_amount: Decimal = Field(sa_column=Column(Numeric(14, 2), nullable=False))
    paid: bool = Field(default=False, nullable=False)
    paid_date: Optional[date_type] = Field(default=None, nullable=True)
    paid_amount: Optional[Decimal] = Field(
        default=None, sa_column=Column(Numeric(14, 2), nullable=True)
    )
    created_at: datetime = Field(
        default_factory=_utcnow, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
