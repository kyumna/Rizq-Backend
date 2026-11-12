from datetime import date, timedelta

from sqlalchemy import select

from app.models.user.model import User
from app.models.zakat_record.model import ZakatRecord
from app.services import zakat as zakat_svc
from tests.conftest import API, GOLD_NISAB, SILVER_NISAB


async def set_profile(client, u, **kw):
    r = await client.patch(f"{API}/auth/me", headers=u["h"], json={"onboarding_complete": True, **kw})
    assert r.status_code == 200, r.text


async def load(db, u) -> User:
    db.expire_all()
    return (await db.execute(select(User).where(User.id == u["id"]))).scalar_one()


async def test_nisab_uses_live_prices(client, user):
    await set_profile(client, user, nisab_standard="gold")
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["nisab_value"] == GOLD_NISAB and s["rates_source"] == "live"
    assert s["above_nisab"] is False and s["hawl_start_date"] is None and s["zakat_estimate"] == 0
    await set_profile(client, user, nisab_standard="silver")
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["nisab_value"] == SILVER_NISAB


async def test_hawl_starts_when_wealth_reaches_nisab(client, user):
    await set_profile(client, user, nisab_standard="silver", initial_savings=SILVER_NISAB - 1)
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["hawl_start_date"] is None
    await client.post(f"{API}/incomes", headers=user["h"], json={"amount": 5, "source": "Gift", "date": date.today().isoformat()})
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["above_nisab"] is True and s["hawl_start_date"] == date.today().isoformat()
    assert s["days_elapsed"] == 0 and s["days_remaining"] == 354
    assert s["zakat_estimate"] == round((SILVER_NISAB + 4) * 0.025, 2)


async def test_other_assets_count_towards_nisab(client, user):
    await set_profile(client, user, nisab_standard="silver", initial_savings=1000, zakatable_assets=SILVER_NISAB)
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["above_nisab"] and s["wealth"] == 1000 + SILVER_NISAB


async def test_hawl_breaks_when_wealth_drops_below_nisab(client, user):
    await set_profile(client, user, nisab_standard="silver", initial_savings=SILVER_NISAB + 100)
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["hawl_start_date"]
    await client.post(f"{API}/expenses", headers=user["h"], json={"amount": 500, "category": "Shopping", "date": date.today().isoformat()})
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["above_nisab"] is False and s["hawl_start_date"] is None and s["progress"] == 0


async def test_completed_hawl_creates_one_record_and_payment_restarts(client, user, db):
    await set_profile(client, user, nisab_standard="silver", initial_savings=100000)
    u = await load(db, user)
    start = u.hawl_start_date
    assert start == date.today()

    due_day = start + timedelta(days=353)
    assert await zakat_svc.evaluate(db, u, due_day) is None  # one day early

    due_day = start + timedelta(days=354)
    rec = await zakat_svc.evaluate(db, u, due_day)
    assert rec is not None and float(rec.zakat_amount) == 2500.00 and rec.paid is False
    assert float(rec.nisab_value_at_hawl) == SILVER_NISAB
    assert await zakat_svc.evaluate(db, u, due_day) is None  # idempotent
    await db.commit()
    count = len((await db.execute(select(ZakatRecord).where(ZakatRecord.user_id == u.id))).scalars().all())
    assert count == 1

    s = (await client.get(f"{API}/zakat/due", headers=user["h"])).json()["data"]
    assert s["zakat_amount"] == 2500 and s["paid"] is False
    st = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert st["due"] is True and st["pending_record"]["id"] == s["id"]

    r = await client.post(f"{API}/zakat/records/{s['id']}/pay", headers=user["h"], json={"paid_amount": 2600})
    assert r.status_code == 200 and r.json()["data"]["paid"] is True and r.json()["data"]["paid_amount"] == 2600
    assert (await client.post(f"{API}/zakat/records/{s['id']}/pay", headers=user["h"])).status_code == 409

    me = (await client.get(f"{API}/auth/me", headers=user["h"])).json()["data"]
    assert me["last_zakat_paid_amount"] == 2600 and me["hawl_start_date"] == date.today().isoformat()  # new hawl
    assert (await client.get(f"{API}/zakat/due", headers=user["h"])).json()["data"] is None
    recs = (await client.get(f"{API}/zakat/records", headers=user["h"])).json()["data"]
    assert len(recs) == 1 and recs[0]["paid"]


async def test_unpaid_obligation_blocks_new_hawl_until_paid(client, user, db):
    await set_profile(client, user, nisab_standard="silver", initial_savings=100000)
    u = await load(db, user)
    await zakat_svc.evaluate(db, u, u.hawl_start_date + timedelta(days=400))
    await db.commit()
    u = await load(db, user)
    assert u.hawl_start_date is None  # waiting on payment
    await zakat_svc.evaluate(db, u, date.today() + timedelta(days=401))
    assert u.hawl_start_date is None


async def test_cannot_pay_someone_elses_record(client, user, db):
    from tests.conftest import make_user
    await set_profile(client, user, nisab_standard="silver", initial_savings=100000)
    u = await load(db, user)
    rec = await zakat_svc.evaluate(db, u, u.hawl_start_date + timedelta(days=354))
    await db.commit()
    other = await make_user(client)
    r = await client.post(f"{API}/zakat/records/{rec.id}/pay", headers=other["h"])
    assert r.status_code == 404


async def test_last_zakat_paid_date_sets_hawl_start(client, user):
    past = (date.today() - timedelta(days=200)).isoformat()
    await set_profile(client, user, nisab_standard="silver", initial_savings=100000, last_zakat_paid_date=past)
    s = (await client.get(f"{API}/zakat/status", headers=user["h"])).json()["data"]
    assert s["hawl_start_date"] == past and s["days_elapsed"] == 200 and s["days_remaining"] == 154
    me = (await client.get(f"{API}/auth/me", headers=user["h"])).json()["data"]
    assert me["last_zakat_paid_date"] == past
    future = (date.today() + timedelta(days=30)).isoformat()
    r = await client.patch(f"{API}/auth/me", headers=user["h"], json={"last_zakat_paid_date": future})
    assert r.status_code == 422
    # below nisab: the date is remembered but no hawl runs
    u2 = (await client.post(f"{API}/auth/register", json={"email": "p@example.com", "password": "password123", "full_name": "P"})).json()["data"]
    h2 = {"Authorization": f"Bearer {u2['access_token']}"}
    await client.patch(f"{API}/auth/me", headers=h2, json={"initial_savings": 10, "nisab_standard": "silver", "last_zakat_paid_date": past})
    s2 = (await client.get(f"{API}/zakat/status", headers=h2)).json()["data"]
    assert s2["hawl_start_date"] is None
