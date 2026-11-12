import os

# Must be set before the app is imported. Tests use their own database and Redis DB.
os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "rizq_test")
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ.pop("DATABASE_URL", None)
os.environ["ENVIRONMENT"] = "local"
os.environ["VAPID_PRIVATE_KEY"] = "XXw5p9OpTcUkoWjteKtjEYRTlb3EBeqNR8gKGBINZBg"
os.environ["VAPID_PUBLIC_KEY"] = (
    "BKHaMb-07Oaz03An09zQCiJIDZlnNTNObeVhNeHXD7mR-O72laZjVxepzDTFqX6kt2ql5nqWxEuZVxzeise-b3c"
)
os.environ["DEMO_RATE_LIMIT_PER_HOUR"] = "1000"

import uuid  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import AsyncSessionLocal, engine  # noqa: E402
from app.core.redis import cache_set_json, get_redis  # noqa: E402
from app.main import app  # noqa: E402
from app.models.base import *  # noqa: E402,F401,F403
from sqlmodel import SQLModel  # noqa: E402

# Deterministic prices: gold nisab = 87.48 g * $100 * 100 = 874,800 ; silver nisab = 612.36 * $1 * 100 = 61,236
RATES = {
    "gold_usd_per_gram": 100.0,
    "silver_usd_per_gram": 1.0,
    "fx": {"USD": 1.0, "PKR": 100.0, "EUR": 0.9},
    "fetched_at": "2026-01-01T00:00:00+00:00",
    "source": "live",
}
GOLD_NISAB = 874800.0
SILVER_NISAB = 61236.0


async def _ensure_test_db() -> None:
    """Create the test database on first run so no manual setup is needed."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings

    url = make_url(str(settings.SQLALCHEMY_DATABASE_URI))
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT",
                                connect_args=settings.db_connect_args)
    async with admin.connect() as conn:
        exists = (await conn.execute(text("select 1 from pg_database where datname = :n"), {"n": url.database})).scalar()
        if not exists:
            await conn.execute(text(f'create database "{url.database}"'))
    await admin.dispose()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    await _ensure_test_db()
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.drop_all)
        await conn.run_sync(SQLModel.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean():
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    await get_redis().flushdb()
    from app.services.rates import CACHE_KEY

    await cache_set_json(CACHE_KEY, RATES, 3600)
    yield


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def db():
    async with AsyncSessionLocal() as session:
        yield session


API = "/api/v1"


async def make_user(client, email=None, password="password123", name="Test User"):
    email = email or f"u{uuid.uuid4().hex[:8]}@example.com"
    r = await client.post(f"{API}/auth/register", json={"email": email, "password": password, "full_name": name})
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    return {"email": email, "password": password, "token": data["access_token"], "id": data["user"]["id"],
            "h": {"Authorization": f"Bearer {data['access_token']}"}}


@pytest_asyncio.fixture
async def user(client):
    return await make_user(client)
