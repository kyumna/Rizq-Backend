import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    """
    The users table.

    SQLModel combines Pydantic and SQLAlchemy — one class serves as:
      1. The DB table definition (table=True)
      2. A Pydantic model for validation

    UUID primary key: safer than auto-increment integers for public APIs
    because they don't leak record counts and can't be enumerated.
    """

    __tablename__ = "users"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        nullable=False,
    )

    # --- Core identity ---
    email: str = Field(unique=True, index=True, max_length=255, nullable=False)
    password_hash: str = Field(max_length=255, nullable=False)
    full_name: str = Field(max_length=255, nullable=False)

    # --- Preferences ---
    currency: str = Field(default="PKR", max_length=10, nullable=False)

    # --- Onboarding data (filled on first login) ---
    # initial_savings is the user's savings balance before they started using Rizq.
    # It seeds the cumulative savings calculation.
    initial_savings: float = Field(default=0.0, nullable=False)

    # nisab_standard determines which metals price to use for zakat calculation:
    # "gold" = 87.48g × gold price/g | "silver" = 612.36g × silver price/g
    nisab_standard: str = Field(default="gold", max_length=10, nullable=False)

    onboarding_complete: bool = Field(default=False, nullable=False)

    # --- Zakat tracking ---
    last_zakat_paid_date: Optional[str] = Field(default=None, max_length=20, nullable=True)
    last_zakat_paid_amount: float = Field(default=0.0, nullable=False)

    # --- Extra onboarding data ---
    # Typical monthly income (shown on the setup screen, informational).
    monthly_income: float = Field(default=0.0, nullable=False)
    # Gold / other zakatable assets (in the user's currency) added to savings for zakat.
    zakatable_assets: float = Field(default=0.0, nullable=False)

    # --- Hawl (zakat year) tracking ---
    # hawl_start_date: day wealth first reached nisab (or the last zakat payment date).
    # hawl_broken: wealth dropped below nisab, so the clock restarts next time it rises above.
    hawl_start_date: Optional[date] = Field(default=None, nullable=True)
    hawl_broken: bool = Field(default=False, nullable=False)

    # --- Locale ---
    # IANA timezone, used to fire the daily reminder at the user's local reminder_time.
    timezone: str = Field(default="Asia/Karachi", max_length=64, nullable=False)

    # --- Demo accounts ---
    # Created by the one-click demo button, purged after DEMO_TTL_HOURS.
    is_demo: bool = Field(default=False, nullable=False, index=True)

    # --- Daily reminder ---
    reminder_enabled: bool = Field(default=True, nullable=False)
    # Stored as HH:MM string (e.g. "21:00") — simpler than a Time column for cross-DB compat
    reminder_time: str = Field(default="21:00", max_length=5, nullable=False)

    # --- Web Push subscription ---
    # The full JSON object the browser returns after calling PushManager.subscribe().
    # Stored as JSONB for efficient querying in Postgres.
    push_subscription: Optional[dict] = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )

    # --- Timestamps ---
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
