"""Serverless-mode pieces: the Postgres key/value store, the scheduler endpoints and the
reminder time window. These run the same way whether Redis is configured or not."""
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from app.core.config import settings
from app.core.redis import PgKV
from app.services import jobs

from tests.conftest import API
from tests.test_notifications_jobs import _ready_user


async def test_kv_set_get_delete_and_expiry():
    kv = PgKV()
    assert await kv.get("a") is None
    await kv.set("a", "1")
    assert await kv.get("a") == "1"
    assert await kv.exists("a") == 1
    await kv.set("b", "x", ex=1)
    assert await kv.get("b") == "x"
    await asyncio.sleep(1.3)
    assert await kv.get("b") is None
    assert await kv.delete("a") == 1
    assert await kv.exists("a") == 0


async def test_kv_nx_only_first_wins_and_expired_can_be_retaken():
    kv = PgKV()
    assert await kv.set("lock", "1", ex=1, nx=True)
    assert not await kv.set("lock", "2", ex=60, nx=True)
    assert await kv.get("lock") == "1"
    await asyncio.sleep(1.3)
    assert await kv.set("lock", "3", ex=60, nx=True)
    assert await kv.get("lock") == "3"


async def test_kv_counter_with_window():
    kv = PgKV()
    assert await kv.incr("n") == 1
    await kv.expire("n", 1)
    assert await kv.incr("n") == 2
    await asyncio.sleep(1.3)
    assert await kv.incr("n") == 1  # window passed, counter restarts
    assert await kv.purge_expired() >= 0


async def test_reminder_sent_late_within_window_but_not_early_or_after_window(client, db):
    await _ready_user(client, db, "Asia/Karachi", "21:00")
    # 21:00 Karachi == 16:00 UTC
    with patch("app.services.notifications.webpush"):
        early = datetime(2026, 11, 11, 15, 59, tzinfo=timezone.utc)
        assert (await jobs.daily_expense_reminders(db, early))["sent"] == 0
        too_late = datetime(2026, 11, 11, 18, 0, tzinfo=timezone.utc)
        assert (await jobs.daily_expense_reminders(db, too_late))["sent"] == 0
        late = datetime(2026, 11, 11, 16, 40, tzinfo=timezone.utc)  # scheduler ran 40 min late
        assert (await jobs.daily_expense_reminders(db, late))["sent"] == 1
        assert (await jobs.daily_expense_reminders(db, late))["sent"] == 0
        await db.commit()


async def test_internal_jobs_disabled_without_secret(client, monkeypatch):
    monkeypatch.setattr(settings._settings, "CRON_SECRET", "")
    r = await client.post(f"{API}/internal/jobs/purge", headers={"Authorization": "Bearer anything"})
    assert r.status_code == 404


async def test_internal_jobs_auth_and_run(client, monkeypatch):
    monkeypatch.setattr(settings._settings, "CRON_SECRET", "s3cret-value")
    url = f"{API}/internal/jobs"
    assert (await client.post(f"{url}/purge")).status_code == 401
    assert (await client.post(f"{url}/purge", headers={"Authorization": "Bearer nope"})).status_code == 401
    good = {"Authorization": "Bearer s3cret-value"}
    assert (await client.post(f"{url}/bogus", headers=good)).status_code == 404
    for name in ("purge", "zakat-due", "monthly-reports", "reminders"):
        r = await client.post(f"{url}/{name}", headers=good)
        assert r.status_code == 200 and r.json()["success"] is True, (name, r.text)
    with patch("app.services.jobs.refresh_rates_job", AsyncMock(return_value={"source": "live"})):
        r = await client.post(f"{url}/rates", headers=good)
    assert r.status_code == 200 and r.json()["data"] == {"source": "live"}
