import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import httpx
import pytest

from app.api import receipts as receipts_api
from app.main import app
from app.services.receipts.queue import run_and_notify
from tests.conftest import receipt_image


@pytest.fixture
async def client(monkeypatch):
    async def sync_enqueue(receipt_id: int, notify: bool = True):
        await run_and_notify(receipt_id, notify=False)

    monkeypatch.setattr(receipts_api, "enqueue_receipt", sync_enqueue)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _register(client, email: str) -> dict:
    r = await client.post("/auth/register", json={"email": email, "password": "password123", "name": email[:3]})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_auth_and_default_household(client):
    h = await _register(client, "ann@example.com")
    assert (await client.post("/auth/register", json={"email": "ann@example.com", "password": "password123"})).status_code == 409
    assert (await client.post("/auth/login", json={"email": "ann@example.com", "password": "wrong-pass"})).status_code == 401
    me = (await client.get("/auth/me", headers=h)).json()
    assert me["email"] == "ann@example.com"
    households = (await client.get("/households", headers=h)).json()
    assert len(households) == 1 and households[0]["my_role"] == "owner" and households[0]["currency"] == "KZT"
    assert (await client.get("/households")).status_code == 401


async def test_receipt_flow_and_family(client, fake_ai):
    owner = await _register(client, "owner@example.com")
    hid = (await client.get("/households", headers=owner)).json()[0]["id"]

    r = await client.post(
        f"/households/{hid}/receipts", headers=owner,
        files={"file": ("check.jpg", receipt_image(), "image/jpeg")}, data={"lat": "43.2", "lon": "76.9"},
    )
    assert r.status_code == 202, r.text
    rid = r.json()["id"]
    receipt = (await client.get(f"/households/{hid}/receipts/{rid}", headers=owner)).json()
    assert receipt["status"] == "done" and len(receipt["items"]) == 4
    assert receipt["items"][0]["product"]["kcal_100g"] == 58

    # ручная правка категории
    cats = {c["slug"]: c["id"] for c in (await client.get("/categories")).json()}
    item_id = receipt["items"][2]["id"]
    r = await client.patch(
        f"/households/{hid}/receipts/{rid}/items/{item_id}", headers=owner,
        json={"category_id": cats["gifts"]},
    )
    assert r.status_code == 200 and r.json()["items"][2]["category_id"] == cats["gifts"]

    summary = (await client.get(
        f"/households/{hid}/analytics/summary", headers=owner,
        params={"date_from": "2026-11-01T00:00:00Z", "date_to": "2026-12-01T00:00:00Z"},
    )).json()
    assert summary["receipts"] == 1 and float(summary["total"]) == 4370
    names = {a["name"] for a in summary["by_category"]}
    assert {"Продукты", "Подарки"} <= names

    series = (await client.get(
        f"/households/{hid}/analytics/timeseries", headers=owner,
        params={"date_from": "2026-11-01T00:00:00Z", "date_to": "2026-12-01T00:00:00Z", "granularity": "month"},
    )).json()
    assert series == [{"period": "2026-11", "amount": "4370.00"}]

    # приглашение в семью
    inv = (await client.post(f"/households/{hid}/invites", headers=owner, json={"role": "child"})).json()
    assert inv["telegram_link"].startswith("https://t.me/aibudget_test_bot?start=join_")
    kid = await _register(client, "kid@example.com")
    joined = (await client.post(f"/households/join/{inv['code']}", headers=kid)).json()
    assert joined["id"] == hid and joined["my_role"] == "child" and len(joined["members"]) == 2

    # ребёнок видит чеки, но не может добавлять/удалять и приглашать
    assert (await client.get(f"/households/{hid}/receipts", headers=kid)).status_code == 200
    r = await client.post(
        f"/households/{hid}/receipts", headers=kid, files={"file": ("c.jpg", receipt_image(), "image/jpeg")}
    )
    assert r.status_code == 403
    assert (await client.delete(f"/households/{hid}/receipts/{rid}", headers=kid)).status_code == 403
    assert (await client.post(f"/households/{hid}/invites", headers=kid, json={})).status_code == 403

    # чужой не видит хозяйство
    stranger = await _register(client, "x@example.com")
    assert (await client.get(f"/households/{hid}/receipts/{rid}", headers=stranger)).status_code == 404

    # цены товара: своя история и свой магазин видны сразу; чужие — только от 3 разных семей
    pid = receipt["items"][0]["product"]["id"]
    prices = (await client.get(f"/households/{hid}/products/{pid}/prices", headers=owner)).json()
    assert len(prices["my_history"]) == 1
    assert [(s["store_name"], s["source"]) for s in prices["stores"]] == [("Magnum", "mine")]  # название сети, а не юрлица
    assert prices["community_min_households"] == 3

    assert (await client.delete(f"/households/{hid}/receipts/{rid}", headers=owner)).status_code == 204


def _tg_hash(data: dict, token: str) -> str:
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    return hmac.new(hashlib.sha256(token.encode()).digest(), check.encode(), hashlib.sha256).hexdigest()


async def test_telegram_login(client):
    data = {"id": "42", "first_name": "Асхат", "auth_date": str(int(time.time()))}
    r = await client.post("/auth/telegram", json={**data, "hash": _tg_hash(data, "123456:TEST")})
    assert r.status_code == 200, r.text
    me = (await client.get("/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})).json()
    assert me["tg_id"] == 42 and me["name"] == "Асхат"
    bad = await client.post("/auth/telegram", json={**data, "hash": "0" * 64})
    assert bad.status_code == 401


async def test_telegram_webapp_login(client):
    fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 7, "first_name": "Дана"})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", b"123456:TEST", hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    r = await client.post("/auth/telegram-webapp", json={"init_data": urlencode(fields)})
    assert r.status_code == 200, r.text


async def test_update_language(client):
    h = await _register(client, "lang@example.com")
    r = await client.patch("/auth/me", headers=h, json={"language": "kk"})
    assert r.status_code == 200 and r.json()["language"] == "kk"
    assert (await client.get("/auth/me", headers=h)).json()["language"] == "kk"
    assert (await client.patch("/auth/me", headers=h, json={"language": "de"})).status_code == 422
    r = await client.patch("/auth/me", headers=h, json={"name": "  Айгерим "})
    assert r.json()["name"] == "Айгерим" and r.json()["language"] == "kk"


async def test_receipt_search_filters_history_before_pagination(client, session):
    from app.models import Receipt, ReceiptStatus, Store

    headers = await _register(client, "search@example.com")
    household = (await client.get("/households", headers=headers)).json()[0]["id"]
    store = Store(name="Архивный магазин", address="Улица Тестовая 50%")
    session.add(store)
    await session.flush()
    target = Receipt(household_id=household, store_id=store.id, status=ReceiptStatus.done, currency="KZT")
    session.add(target)
    await session.flush()
    target_id = target.id
    session.add_all(
        Receipt(household_id=household, status=ReceiptStatus.done, currency="KZT") for _ in range(101)
    )
    await session.commit()

    path = f"/households/{household}/receipts"
    latest = await client.get(path, headers=headers, params={"limit": 100})
    assert target_id not in [item["id"] for item in latest.json()]

    for term in ("АРХИВНЫЙ", "тестовая 50%", f"№{target_id}"):
        result = await client.get(path, headers=headers, params={"limit": 1, "search": term})
        assert result.status_code == 200
        assert [item["id"] for item in result.json()] == [target_id]

    result = await client.get(path, headers=headers, params={"search": "50_"})
    assert result.json() == []
