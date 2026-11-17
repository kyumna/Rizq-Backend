from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from pywebpush import WebPushException
from sqlalchemy import select

from app.models.user.model import User
from app.models.monthly_summary.model import MonthlySummary
from app.services import jobs
from tests.conftest import API, make_user

SUB = {"endpoint": "https://push.example.com/abc123", "keys": {"p256dh": "BPk" + "x" * 80, "auth": "authsecret123"}}


async def reload(db, u) -> User:
    db.expire_all()
    return (await db.execute(select(User).where(User.id == u["id"]))).scalar_one()


async def test_vapid_key_endpoint(client):
    d = (await client.get(f"{API}/notifications/vapid-key")).json()["data"]
    assert d["enabled"] is True and d["public_key"].startswith("B")


async def test_subscribe_unsubscribe(client, user):
    r = await client.post(f"{API}/notifications/subscribe", headers=user["h"], json=SUB)
    assert r.status_code == 201
    assert (await client.get(f"{API}/auth/me", headers=user["h"])).json()["data"]["push_enabled"] is True
    bad = await client.post(f"{API}/notifications/subscribe", headers=user["h"], json={"endpoint": SUB["endpoint"], "keys": {}})
    assert bad.status_code == 422
    await client.delete(f"{API}/notifications/subscribe", headers=user["h"])
    assert (await client.get(f"{API}/auth/me", headers=user["h"])).json()["data"]["push_enabled"] is False
    r = await client.post(f"{API}/notifications/test", headers=user["h"])
    assert r.status_code == 400


async def test_test_push_sends_signed_payload(client, user):
    await client.post(f"{API}/notifications/subscribe", headers=user["h"], json=SUB)
    with patch("app.services.notifications.webpush") as wp:
        r = await client.post(f"{API}/notifications/test", headers=user["h"])
    assert r.status_code == 200
    kwargs = wp.call_args.kwargs
    assert kwargs["subscription_info"]["endpoint"] == SUB["endpoint"]
    assert "mailto:" in kwargs["vapid_claims"]["sub"] and kwargs["vapid_private_key"] is not None
    assert '"title"' in kwargs["data"]


async def test_expired_subscription_is_removed(client, user, db):
    await client.post(f"{API}/notifications/subscribe", headers=user["h"], json=SUB)

    class Resp:
        status_code = 410

    with patch("app.services.notifications.webpush", side_effect=WebPushException("gone", response=Resp())):
        r = await client.post(f"{API}/notifications/test", headers=user["h"])
    assert r.status_code == 502
    assert (await reload(db, user)).push_subscription is None


async def _ready_user(client, db, tz="Asia/Karachi", time="21:00", **extra):
    u = await make_user(client)
    await client.patch(f"{API}/auth/me", headers=u["h"], json={"onboarding_complete": True, "timezone": tz, "reminder_time": time, **extra})
    await client.post(f"{API}/notifications/subscribe", headers=u["h"], json=SUB)
    return u


async def test_daily_reminder_fires_at_local_time_once(client, db):
    u = await _ready_user(client, db, "Asia/Karachi", "21:00")
    # 21:00 in Karachi (UTC+5) == 16:00 UTC
    at = datetime(2026, 11, 11, 16, 0, tzinfo=timezone.utc)
    with patch("app.services.notifications.webpush") as wp:
        assert (await jobs.daily_expense_reminders(db, at))["sent"] == 1
        assert (await jobs.daily_expense_reminders(db, at))["sent"] == 0  # de-duplicated
        assert (await jobs.daily_expense_reminders(db, at.replace(hour=15)))["sent"] == 0  # wrong minute
        await db.commit()
    assert wp.call_count == 1


async def test_daily_reminder_skipped_if_already_logged_or_disabled(client, db):
    u = await _ready_user(client, db, "Asia/Karachi", "21:00")
    await client.post(f"{API}/expenses", headers=u["h"], json={"amount": 5, "category": "Food", "date": "2026-11-11"})
    at = datetime(2026, 11, 11, 16, 0, tzinfo=timezone.utc)
    with patch("app.services.notifications.webpush") as wp:
        assert (await jobs.daily_expense_reminders(db, at))["sent"] == 0
    u2 = await _ready_user(client, db, "Asia/Karachi", "21:00", reminder_enabled=False)
    with patch("app.services.notifications.webpush") as wp:
        assert (await jobs.daily_expense_reminders(db, at))["sent"] == 0
        wp.assert_not_called()


async def test_reminder_respects_timezones(client, db):
    await _ready_user(client, db, "America/New_York", "21:00")  # 02:00 UTC next day (EST in Nov)
    with patch("app.services.notifications.webpush") as wp:
        assert (await jobs.daily_expense_reminders(db, datetime(2026, 11, 12, 2, 0, tzinfo=timezone.utc)))["sent"] == 1
        assert (await jobs.daily_expense_reminders(db, datetime(2026, 11, 11, 16, 0, tzinfo=timezone.utc)))["sent"] == 0


async def test_check_zakat_due_job_creates_record_and_notifies(client, db):
    u = await _ready_user(client, db, nisab_standard="silver", initial_savings=100000)
    row = await reload(db, u)
    assert row.hawl_start_date is not None
    row.hawl_start_date = date.today() - timedelta(days=360)
    await db.commit()
    with patch("app.services.notifications.webpush") as wp:
        stats = await jobs.check_zakat_due(db)
        await db.commit()
        again = await jobs.check_zakat_due(db)
        await db.commit()
    assert stats["due_created"] == 1 and wp.call_count == 1
    assert again["due_created"] == 0
    due = (await client.get(f"{API}/zakat/due", headers=u["h"])).json()["data"]
    assert due["zakat_amount"] == 2500


async def test_monthly_report_job(client, db):
    u = await _ready_user(client, db, initial_savings=0)
    await client.post(f"{API}/incomes", headers=u["h"], json={"amount": 9000, "source": "Salary", "date": "2026-10-01"})
    await client.post(f"{API}/expenses", headers=u["h"], json={"amount": 4000, "category": "Food", "date": "2026-10-09"})
    now = datetime(2026, 11, 2, 1, 0, tzinfo=timezone.utc)
    with patch("app.services.notifications.webpush") as wp:
        stats = await jobs.generate_monthly_reports(db, now)
        await db.commit()
    assert stats["summaries"] == 1 and stats["notified"] == 1 and wp.call_count == 1
    s = (await db.execute(select(MonthlySummary).where(MonthlySummary.user_id == u["id"]))).scalar_one()
    assert (s.year, s.month, float(s.monthly_savings), s.report_generated) == (2026, 10, 5000.0, True)


async def test_purge_demo_users(client, db):
    r = await client.post(f"{API}/auth/demo")
    keep = await make_user(client)
    assert r.status_code == 201
    assert await jobs.purge_demo_users(db) == 0  # fresh demo is kept
    await db.commit()
    n = await jobs.purge_demo_users(db, datetime.utcnow() + timedelta(hours=25))
    await db.commit()
    assert n == 1
    assert (await client.get(f"{API}/auth/me", headers=keep["h"])).status_code == 200


async def test_health_and_envelope_404(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json()["success"] is True
    r = await client.get("/health/deep")
    from app.core.redis import use_redis

    assert r.status_code == 200 and r.json()["data"] == {"database": "ok", ("redis" if use_redis() else "kv_store"): "ok"}
    r = await client.get("/nope")
    assert r.status_code == 404 and r.json()["success"] is False
