from datetime import datetime

from sqlalchemy import Column, DateTime
from sqlmodel import Field, SQLModel


class KVEntry(SQLModel, table=True):
    """Tiny key/value store with expiry. Replaces Redis when the API runs serverless
    (token revocation, login throttling, one-time job locks, the price cache)."""

    __tablename__ = "kv_store"

    key: str = Field(primary_key=True, max_length=255)
    value: str = Field(default="")
    expires_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True, index=True)
    )
