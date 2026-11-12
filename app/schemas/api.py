"""Request/response schemas. Every response is wrapped in the standard envelope
`{success, message, data}`."""
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

T = TypeVar("T")

EXPENSE_CATEGORIES = [
    "Food", "Transport", "Bills", "Shopping", "Health", "Education",
    "Rent", "Entertainment", "Charity", "Other",
]
INCOME_SOURCES = ["Salary", "Business", "Freelance", "Gift", "Investment", "Other"]


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str = "OK"
    data: Optional[T] = None


def ok(data: Any = None, message: str = "OK") -> dict:
    return {"success": True, "message": message, "data": data}


# ---------- auth / user ----------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    currency: str
    initial_savings: float
    monthly_income: float
    zakatable_assets: float
    nisab_standard: str
    onboarding_complete: bool
    hawl_start_date: Optional[date] = None
    last_zakat_paid_date: Optional[str] = None
    last_zakat_paid_amount: float
    timezone: str
    reminder_enabled: bool
    reminder_time: str
    is_demo: bool
    push_enabled: bool = False


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    currency: Optional[str] = Field(default=None, min_length=1, max_length=10)
    initial_savings: Optional[float] = Field(default=None, ge=0)
    monthly_income: Optional[float] = Field(default=None, ge=0)
    zakatable_assets: Optional[float] = Field(default=None, ge=0)
    nisab_standard: Optional[str] = Field(default=None, pattern="^(gold|silver)$")
    onboarding_complete: Optional[bool] = None
    reminder_enabled: Optional[bool] = None
    reminder_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: Optional[str] = Field(default=None, max_length=64)
    # Setup screen: when zakat was last paid. The new hawl counts from this date.
    last_zakat_paid_date: Optional[date] = None

    @field_validator("last_zakat_paid_date")
    @classmethod
    def _not_future(cls, v: Optional[date]) -> Optional[date]:
        if v is not None and v > date.today() + timedelta(days=1):
            raise ValueError("Date cannot be in the future")
        return v

    @field_validator("currency")
    @classmethod
    def _upper(cls, v: Optional[str]) -> Optional[str]:
        return v.upper() if v else v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(v)
        except Exception as exc:
            raise ValueError("Unknown timezone") from exc
        return v


# ---------- expenses / incomes ----------
class ExpenseIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    category: str = Field(min_length=1, max_length=50)
    description: Optional[str] = Field(default=None, max_length=500)
    date: date


class ExpenseUpdate(BaseModel):
    amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    category: Optional[str] = Field(default=None, min_length=1, max_length=50)
    description: Optional[str] = Field(default=None, max_length=500)
    date: Optional[date] = None


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount: float
    category: str
    description: Optional[str] = None
    date: date
    created_at: datetime


class IncomeIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    source: str = Field(min_length=1, max_length=50)
    description: Optional[str] = Field(default=None, max_length=500)
    date: date


class IncomeUpdate(BaseModel):
    amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    source: Optional[str] = Field(default=None, min_length=1, max_length=50)
    description: Optional[str] = Field(default=None, max_length=500)
    date: Optional[date] = None


class IncomeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount: float
    source: str
    description: Optional[str] = None
    date: date
    created_at: datetime


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------- summaries ----------
class SummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    year: int
    month: int
    total_income: float
    total_expenses: float
    monthly_savings: float
    cumulative_savings: float
    report_generated: bool = False


# ---------- zakat ----------
class ZakatRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hawl_start_date: date
    zakat_due_date: date
    savings_at_hawl: float
    nisab_value_at_hawl: float
    zakat_amount: float
    paid: bool
    paid_date: Optional[date] = None
    paid_amount: Optional[float] = None


class ZakatPayIn(BaseModel):
    paid_amount: Optional[Decimal] = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    paid_date: Optional[date] = None


class ZakatStatus(BaseModel):
    nisab_standard: str
    nisab_value: float
    wealth: float
    above_nisab: bool
    hawl_start_date: Optional[date] = None
    hawl_due_date: Optional[date] = None
    days_elapsed: int
    days_remaining: Optional[int] = None
    hawl_days: int
    progress: float
    zakat_estimate: float
    due: bool
    pending_record: Optional[ZakatRecordOut] = None
    gold_price_per_gram: float
    silver_price_per_gram: float
    rates_source: str


# ---------- notifications ----------
class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=10)
    keys: dict[str, str]
    expirationTime: Optional[float] = None

    @field_validator("keys")
    @classmethod
    def _keys(cls, v: dict) -> dict:
        if not v.get("p256dh") or not v.get("auth"):
            raise ValueError("keys.p256dh and keys.auth are required")
        return v
