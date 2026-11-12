from tests.conftest import API, make_user


async def test_register_login_me(client):
    u = await make_user(client, email="Ali@Example.com")
    r = await client.get(f"{API}/auth/me", headers=u["h"])
    body = r.json()
    assert r.status_code == 200 and body["success"] is True
    assert body["data"]["email"] == "ali@example.com"  # normalised
    assert "password" not in str(body).lower()
    r = await client.post(f"{API}/auth/login", json={"email": "ALI@example.com", "password": u["password"]})
    assert r.status_code == 200 and r.json()["data"]["access_token"]


async def test_duplicate_and_validation(client):
    await make_user(client, email="dup@example.com")
    r = await client.post(f"{API}/auth/register", json={"email": "dup@example.com", "password": "password123", "full_name": "X"})
    assert r.status_code == 409 and r.json()["success"] is False
    r = await client.post(f"{API}/auth/register", json={"email": "bad", "password": "short", "full_name": "X"})
    assert r.status_code == 422 and r.json()["success"] is False


async def test_wrong_password_and_lockout(client):
    u = await make_user(client)
    for _ in range(10):
        r = await client.post(f"{API}/auth/login", json={"email": u["email"], "password": "nope-nope"})
        assert r.status_code == 401
    r = await client.post(f"{API}/auth/login", json={"email": u["email"], "password": u["password"]})
    assert r.status_code == 429


async def test_logout_revokes_token(client, user):
    assert (await client.get(f"{API}/auth/me", headers=user["h"])).status_code == 200
    assert (await client.post(f"{API}/auth/logout", headers=user["h"])).status_code == 200
    r = await client.get(f"{API}/auth/me", headers=user["h"])
    assert r.status_code == 401 and r.json()["success"] is False


async def test_requires_auth(client):
    for path in ("/auth/me", "/expenses", "/incomes", "/dashboard", "/zakat/status", "/summaries"):
        r = await client.get(API + path)
        assert r.status_code == 401, path
    r = await client.get(API + "/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


async def test_update_profile(client, user):
    r = await client.patch(f"{API}/auth/me", headers=user["h"], json={
        "initial_savings": 5000, "nisab_standard": "silver", "reminder_time": "08:30",
        "timezone": "Asia/Karachi", "onboarding_complete": True, "currency": "pkr"})
    d = r.json()["data"]
    assert r.status_code == 200
    assert d["initial_savings"] == 5000 and d["nisab_standard"] == "silver"
    assert d["reminder_time"] == "08:30" and d["currency"] == "PKR" and d["onboarding_complete"] is True
    bad = await client.patch(f"{API}/auth/me", headers=user["h"], json={"reminder_time": "25:99"})
    assert bad.status_code == 422
    bad = await client.patch(f"{API}/auth/me", headers=user["h"], json={"timezone": "Mars/Base"})
    assert bad.status_code == 422
    bad = await client.patch(f"{API}/auth/me", headers=user["h"], json={"nisab_standard": "platinum"})
    assert bad.status_code == 422


async def test_demo_account(client):
    r = await client.post(f"{API}/auth/demo")
    assert r.status_code == 201
    data = r.json()["data"]
    h = {"Authorization": f"Bearer {data['access_token']}"}
    assert data["user"]["is_demo"] is True and data["user"]["onboarding_complete"] is True
    dash = (await client.get(f"{API}/dashboard", headers=h)).json()["data"]
    assert len(dash["history"]) == 6 and dash["recent"] and dash["month"]["total_income"] > 0
    assert dash["zakat"]["above_nisab"] is True and dash["zakat"]["days_remaining"] is not None


async def test_delete_account_cascades(client, user, db):
    await client.post(f"{API}/expenses", headers=user["h"], json={"amount": 10, "category": "Food", "date": "2026-11-01"})
    assert (await client.delete(f"{API}/auth/me", headers=user["h"])).status_code == 200
    from sqlalchemy import text
    n = (await db.execute(text("select count(*) from expenses"))).scalar_one()
    assert n == 0
