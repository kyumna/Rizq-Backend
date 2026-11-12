"""One-click demo account: a throwaway user with ~6 months of realistic data."""
import random
import secrets
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.expense.model import Expense
from app.models.income.model import Income
from app.models.user.model import User

EXPENSE_PLAN = [
    # category, (min, max), avg entries per month, notes
    ("Food", (350, 2800), 11, ["Groceries", "Lunch", "Dinner out", "Fruit & veg", "Bakery"]),
    ("Transport", (200, 1800), 7, ["Fuel", "Ride", "Bus pass"]),
    ("Bills", (2500, 14000), 3, ["Electricity", "Internet", "Gas", "Phone"]),
    ("Shopping", (900, 9000), 2, ["Clothes", "Household", "Gift"]),
    ("Health", (500, 4500), 1, ["Pharmacy", "Clinic"]),
    ("Charity", (500, 5000), 2, ["Sadaqah", "Masjid donation"]),
    ("Entertainment", (400, 3000), 1, ["Movie", "Subscription"]),
]


def _months_back(today: date, n: int) -> tuple[int, int]:
    y, m = today.year, today.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return y, m


async def create_demo_user(db: AsyncSession, today: date | None = None) -> User:
    today = today or date.today()
    rnd = random.Random(secrets.randbits(32))
    user = User(
        email=f"demo-{secrets.token_hex(6)}@demo.rizq.app",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        full_name="Demo User",
        currency="PKR",
        initial_savings=450000.0,
        monthly_income=140000.0,
        zakatable_assets=100000.0,
        nisab_standard="silver",
        onboarding_complete=True,
        is_demo=True,
        reminder_enabled=False,
        # Backdated so the demo shows a hawl that is well under way.
        hawl_start_date=today - timedelta(days=292),
    )
    db.add(user)
    await db.flush()

    for back in range(6, -1, -1):
        y, m = _months_back(today, back)
        month_start = date(y, m, 1)
        next_start = date(y + (m == 12), (m % 12) + 1, 1)
        last_day = min(next_start - timedelta(days=1), today)
        if last_day < month_start:
            continue
        span = (last_day - month_start).days + 1

        if month_start <= today:
            db.add(Income(user_id=user.id, amount=Decimal("140000"), source="Salary",
                          description="Monthly salary", date=month_start))
        if back % 2 == 1 and span > 12:
            db.add(Income(user_id=user.id, amount=Decimal(rnd.randrange(8, 30) * 1000), source="Freelance",
                          description="Side project", date=month_start + timedelta(days=11)))

        scale = span / 30.0 if back == 0 else 1.0
        for cat, (lo, hi), per_month, notes in EXPENSE_PLAN:
            for _ in range(max(1, round(per_month * scale))):
                day = month_start + timedelta(days=rnd.randrange(span))
                db.add(Expense(user_id=user.id, amount=Decimal(rnd.randrange(lo, hi)), category=cat,
                               description=rnd.choice(notes), date=day))

    # Make sure "today" and "yesterday" have entries so the dashboard looks alive.
    db.add(Expense(user_id=user.id, amount=Decimal("640"), category="Food", description="Lunch", date=today))
    db.add(Expense(user_id=user.id, amount=Decimal("1250"), category="Transport", description="Fuel",
                   date=today - timedelta(days=1)))
    await db.flush()
    return user
