from tests.conftest import API, make_user


async def add_expense(client, u, amount=100, category="Food", date="2026-11-05", description=None):
    r = await client.post(f"{API}/expenses", headers=u["h"],
                          json={"amount": amount, "category": category, "date": date, "description": description})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def test_expense_crud(client, user):
    e = await add_expense(client, user, 250.5, "Food", description="lunch")
    assert e["amount"] == 250.5
    r = await client.get(f"{API}/expenses/{e['id']}", headers=user["h"])
    assert r.json()["data"]["description"] == "lunch"
    r = await client.patch(f"{API}/expenses/{e['id']}", headers=user["h"], json={"amount": 300, "category": "Bills"})
    assert r.json()["data"]["amount"] == 300 and r.json()["data"]["category"] == "Bills"
    r = await client.delete(f"{API}/expenses/{e['id']}", headers=user["h"])
    assert r.status_code == 200
    assert (await client.get(f"{API}/expenses/{e['id']}", headers=user["h"])).status_code == 404


async def test_income_crud(client, user):
    r = await client.post(f"{API}/incomes", headers=user["h"], json={"amount": 90000, "source": "Salary", "date": "2026-11-01"})
    assert r.status_code == 201
    i = r.json()["data"]
    r = await client.patch(f"{API}/incomes/{i['id']}", headers=user["h"], json={"source": "Business"})
    assert r.json()["data"]["source"] == "Business"
    r = await client.get(f"{API}/incomes?month=11&year=2026", headers=user["h"])
    assert r.json()["data"]["total"] == 1 and r.json()["data"]["total_amount"] == 90000


async def test_list_filters_and_pagination(client, user):
    for d, c, a in [("2026-10-30", "Food", 10), ("2026-11-02", "Food", 20), ("2026-11-03", "Bills", 30), ("2026-11-04", "Food", 40)]:
        await add_expense(client, user, a, c, d)
    r = (await client.get(f"{API}/expenses?month=11&year=2026", headers=user["h"])).json()["data"]
    assert r["total"] == 3 and r["total_amount"] == 90
    assert [x["date"] for x in r["items"]] == ["2026-11-04", "2026-11-03", "2026-11-02"]  # newest first
    r = (await client.get(f"{API}/expenses?month=11&year=2026&category=Food", headers=user["h"])).json()["data"]
    assert r["total"] == 2 and r["total_amount"] == 60
    r = (await client.get(f"{API}/expenses?page=2&page_size=3", headers=user["h"])).json()["data"]
    assert r["total"] == 4 and len(r["items"]) == 1


async def test_validation(client, user):
    for body in ({"amount": -5, "category": "Food", "date": "2026-11-01"},
                 {"amount": 0, "category": "Food", "date": "2026-11-01"},
                 {"amount": 5, "category": "", "date": "2026-11-01"},
                 {"amount": 5, "category": "Food", "date": "not-a-date"},
                 {"amount": 5, "category": "Food"}):
        r = await client.post(f"{API}/expenses", headers=user["h"], json=body)
        assert r.status_code == 422, body
    assert (await client.get(f"{API}/expenses?month=13", headers=user["h"])).status_code == 422
    assert (await client.get(f"{API}/expenses/not-a-uuid", headers=user["h"])).status_code == 422


async def test_users_cannot_see_each_others_data(client, user):
    other = await make_user(client)
    e = await add_expense(client, user, 100)
    assert (await client.get(f"{API}/expenses/{e['id']}", headers=other["h"])).status_code == 404
    assert (await client.patch(f"{API}/expenses/{e['id']}", headers=other["h"], json={"amount": 1})).status_code == 404
    assert (await client.delete(f"{API}/expenses/{e['id']}", headers=other["h"])).status_code == 404
    assert (await client.get(f"{API}/expenses", headers=other["h"])).json()["data"]["total"] == 0
    assert (await client.get(f"{API}/expenses/{e['id']}", headers=user["h"])).status_code == 200


async def test_dashboard_cache_invalidates_on_write(client, user):
    await client.patch(f"{API}/auth/me", headers=user["h"], json={"initial_savings": 1000, "onboarding_complete": True})
    d1 = (await client.get(f"{API}/dashboard", headers=user["h"])).json()["data"]
    assert d1["cumulative_savings"] == 1000
    await client.post(f"{API}/incomes", headers=user["h"], json={"amount": 500, "source": "Salary", "date": d1["today"]})
    await client.post(f"{API}/expenses", headers=user["h"], json={"amount": 120.25, "category": "Food", "date": d1["today"]})
    d2 = (await client.get(f"{API}/dashboard", headers=user["h"])).json()["data"]
    assert d2["cumulative_savings"] == 1379.75
    assert d2["month"]["monthly_savings"] == 379.75
    assert d2["logged_today"] is True and d2["has_income_this_month"] is True
    assert d2["categories"] == [{"category": "Food", "amount": 120.25}]
    assert d2["recent"][0]["type"] in ("income", "expense") and len(d2["recent"]) == 2


async def test_summaries_and_pdf(client, user):
    await client.patch(f"{API}/auth/me", headers=user["h"], json={"initial_savings": 1000})
    await client.post(f"{API}/incomes", headers=user["h"], json={"amount": 5000, "source": "Salary", "date": "2026-10-01"})
    await client.post(f"{API}/expenses", headers=user["h"], json={"amount": 1800, "category": "Rent", "date": "2026-10-03"})
    s = (await client.get(f"{API}/summaries/2026/10", headers=user["h"])).json()["data"]
    assert s["total_income"] == 5000 and s["total_expenses"] == 1800 and s["monthly_savings"] == 3200
    assert s["cumulative_savings"] == 4200 and s["categories"][0]["category"] == "Rent"
    g = await client.post(f"{API}/summaries/generate", headers=user["h"], json={"year": 2026, "month": 10})
    assert g.status_code == 201
    await client.post(f"{API}/summaries/generate", headers=user["h"], json={"year": 2026, "month": 10})  # idempotent
    lst = (await client.get(f"{API}/summaries", headers=user["h"])).json()["data"]
    assert len(lst) == 1 and lst[0]["monthly_savings"] == 3200
    pdf = await client.get(f"{API}/reports/2026/10/pdf", headers=user["h"])
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and len(pdf.content) > 1500
    assert "rizq-report-2026-10.pdf" in pdf.headers["content-disposition"]
    assert (await client.get(f"{API}/reports/2099/01/pdf", headers=user["h"])).status_code == 400
    assert (await client.get(f"{API}/summaries/2026/13", headers=user["h"])).status_code == 422
