from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.api import receipts as receipts_api
from app.main import app
from app.models import (
    Budget,
    ContributionSource,
    Receipt,
    ReceiptItem,
    ReceiptStatus,
    SavingsGoal,
    User,
    WishDecision,
    WishlistItem,
)
from app.services import notify
from app.services.accounts import create_household
from app.services.budgets import Month, budget_statuses, check_budget_alerts
from app.services.categories import categories_by_slug
from app.services.goals import GoalError, contribute, decide_wish, goal_status, months_between
from app.services.receipts import queue
from tests.conftest import receipt_image

ALMATY = ZoneInfo("Asia/Almaty")


async def _family(session):
    user = User(name="Айгерим", tg_id=111)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    return user, household


async def _receipt(session, household, user, when: datetime, items: list[tuple[str, int]]):
    cats = await categories_by_slug(session)
    r = Receipt(household_id=household.id, user_id=user.id, purchased_at=when.astimezone(UTC),
                status=ReceiptStatus.done, currency="KZT")
    for pos, (slug, total) in enumerate(items):
        r.items.append(ReceiptItem(position=pos, raw_name=slug, total=Decimal(total), category_id=cats[slug].id))
    r.total = sum((i.total for i in r.items), Decimal(0))
    session.add(r)
    await session.commit()
    return r


async def _budgets(session, household, **limits):
    cats = await categories_by_slug(session)
    for slug, limit in limits.items():
        category_id = None if slug == "total" else cats[slug.replace("__", ".")].id
        session.add(Budget(household_id=household.id, category_id=category_id, monthly_limit=Decimal(limit)))
    await session.commit()


async def test_budget_status_subtree_forecast_and_allowance(session):
    user, household = await _family(session)
    await _budgets(session, household, total=100000, food=20000, alcohol=5000)
    await _receipt(session, household, user, datetime(2026, 12, 2, 12, tzinfo=ALMATY),
                   [("food.dairy", 3000), ("food.meat", 7000), ("household", 2000)])
    # 30 ноября 23:30 по Алматы — это ноябрь, в декабрьский лимит не входит
    await _receipt(session, household, user, datetime(2026, 11, 30, 23, 30, tzinfo=ALMATY), [("food.meat", 9999)])

    now = datetime(2026, 12, 10, 12, tzinfo=ALMATY)  # 10-й день из 31
    st = {s.category_name: s for s in await budget_statuses(session, household, now=now)}

    food = st["Продукты"]
    assert food.spent == Decimal("10000.00")  # молочное + мясо входят в «Продукты»
    assert food.percent == 50.0 and food.level == "ok"
    assert food.forecast == Decimal("31000.00") and food.forecast_over  # 10000 за 10 дней → 31000 за месяц
    assert food.daily_allowance == Decimal("454.55")  # 10000 / 22 оставшихся дня

    assert st["Все расходы"].spent == Decimal("12000.00")
    assert st["Алкоголь"].spent == 0 and st["Алкоголь"].level == "ok"

    november = {s.category_name: s for s in await budget_statuses(session, household, Month(2026, 11), now=now)}
    assert november["Продукты"].spent == Decimal("9999.00") and november["Продукты"].daily_allowance is None


async def test_alerts_sent_once_per_threshold(session):
    user, household = await _family(session)
    await _budgets(session, household, food=10000)
    when = datetime.now(UTC)
    await _receipt(session, household, user, when, [("food.dairy", 8500)])
    msgs = await check_budget_alerts(session, household, when)
    assert len(msgs) == 1 and "🟡" in msgs[0].text() and "85%" in msgs[0].text()
    assert msgs[0].text("en").startswith("🟡 “Groceries”: 85% of the limit spent")
    assert await check_budget_alerts(session, household, when) == []  # повторно не шлём

    await _receipt(session, household, user, when, [("food.meat", 2000)])
    msgs = await check_budget_alerts(session, household, when)
    assert len(msgs) == 1 and "🔴" in msgs[0].text() and "исчерпан" in msgs[0].text()
    assert "«Азық-түлік» лимиті таусылды" in msgs[0].text("kk")
    assert await check_budget_alerts(session, household, when) == []


async def test_new_receipt_notifies_family_about_budget(session, fake_ai, monkeypatch):
    user, household = await _family(session)
    await _budgets(session, household, food=4000)
    fake_ai.extraction.purchased_at = datetime.now(ALMATY).strftime("%Y-%m-%dT%H:%M:%S")
    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))
        return True

    monkeypatch.setattr(queue, "send_telegram", fake_send)
    monkeypatch.setattr(notify, "send_telegram", fake_send)
    from app.services.receipts.create import create_receipt

    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    await queue.run_and_notify(r.id)
    texts = [t for _, t in sent]
    assert any("Лимит «Продукты» исчерпан" in t for t in texts), texts
    assert any(t.startswith("🧾 Чек") for t in texts)


def test_months_between():
    assert months_between(date(2026, 12, 3), date(2027, 6, 3)) == 7
    assert months_between(date(2026, 12, 3), date(2027, 6, 1)) == 6
    assert months_between(date(2026, 12, 3), date(2026, 12, 20)) == 1
    assert months_between(date(2026, 12, 3), date(2026, 11, 1)) == 1


async def test_goal_progress_and_contributions(session):
    user, household = await _family(session)
    goal = SavingsGoal(household_id=household.id, name="Отпуск", target_amount=Decimal(600000),
                       deadline=date.today() + timedelta(days=180), contributions=[])
    session.add(goal)
    await session.flush()
    await contribute(session, goal, user.id, Decimal(60000))
    st = goal_status(goal)
    assert st.saved == Decimal("60000.00") and st.percent == 10.0
    assert st.monthly_needed is not None and Decimal(70000) <= st.monthly_needed <= Decimal(90000)
    assert st.monthly_pace > 0 and st.eta is not None

    with pytest.raises(GoalError):
        await contribute(session, goal, user.id, Decimal(-70000))
    await contribute(session, goal, user.id, Decimal(-10000))
    assert goal_status(goal).saved == Decimal("50000.00")

    await contribute(session, goal, user.id, Decimal(550000))
    assert goal.achieved_at is not None and goal_status(goal).remaining == 0


async def test_wishlist_cool_off_and_refusal_to_goal(session):
    user, household = await _family(session)
    goal = SavingsGoal(household_id=household.id, name="Подушка", target_amount=Decimal(100000), contributions=[])
    wish = WishlistItem(household_id=household.id, user_id=user.id, title="Наушники", price=Decimal(25000),
                        cool_off_hours=24)
    session.add_all([goal, wish])
    await session.flush()

    with pytest.raises(GoalError, match="Подождите"):
        await decide_wish(session, wish, WishDecision.bought, user.id)
    await decide_wish(session, wish, WishDecision.refused, user.id, goal)
    assert wish.decision == WishDecision.refused and wish.goal_id == goal.id
    assert goal.contributions[-1].source == ContributionSource.wishlist
    assert goal_status(goal).saved == Decimal("25000.00")
    with pytest.raises(GoalError, match="уже принято"):
        await decide_wish(session, wish, WishDecision.bought, user.id, force=True)


# ---------------- API ----------------


@pytest.fixture
async def client(monkeypatch):
    async def sync_enqueue(receipt_id: int, notify: bool = True):
        await queue.run_and_notify(receipt_id, notify=False)

    monkeypatch.setattr(receipts_api, "enqueue_receipt", sync_enqueue)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _register(client, email: str) -> dict:
    r = await client.post("/auth/register", json={"email": email, "password": "password123", "name": email[:3]})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_money_api(client):
    owner = await _register(client, "owner@example.com")
    hid = (await client.get("/households", headers=owner)).json()[0]["id"]
    cats = {c["slug"]: c["id"] for c in (await client.get("/categories")).json()}

    r = await client.post(f"/households/{hid}/budgets", headers=owner,
                          json={"category_id": cats["food"], "monthly_limit": "50000"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert len(body["month"]) == 7 and body["budgets"][0]["category_name"] == "Продукты"
    assert body["budgets"][0]["spent"] == "0.00" and body["budgets"][0]["level"] == "ok"
    dup = await client.post(f"/households/{hid}/budgets", headers=owner,
                            json={"category_id": cats["food"], "monthly_limit": "1"})
    assert dup.status_code == 409
    total = await client.post(f"/households/{hid}/budgets", headers=owner, json={"monthly_limit": "300000"})
    assert [b["category_name"] for b in total.json()["budgets"]] == ["Продукты", "Все расходы"]
    bid = body["budgets"][0]["id"]
    r = await client.patch(f"/households/{hid}/budgets/{bid}", headers=owner, json={"monthly_limit": "60000"})
    assert r.json()["budgets"][0]["limit"] == "60000.00"
    assert (await client.get(f"/households/{hid}/budgets", params={"month": "2026-13"}, headers=owner)).status_code == 400

    # копилка
    g = await client.post(f"/households/{hid}/goals", headers=owner,
                          json={"name": "Отпуск", "emoji": "🏖", "target_amount": "500000", "deadline": "2027-06-01"})
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    r = await client.post(f"/households/{hid}/goals/{gid}/contributions", headers=owner, json={"amount": "100000"})
    assert r.status_code == 201 and r.json()["saved"] == "100000.00" and r.json()["percent"] == 20.0
    assert r.json()["monthly_needed"] is not None and r.json()["recent"][0]["amount"] == "100000.00"
    r = await client.post(f"/households/{hid}/goals/{gid}/contributions", headers=owner, json={"amount": "-200000"})
    assert r.status_code == 400

    # желания: ребёнок может добавить, но не может отправлять деньги в копилку
    inv = (await client.post(f"/households/{hid}/invites", headers=owner, json={"role": "child"})).json()
    kid = await _register(client, "kid@example.com")
    await client.post(f"/households/join/{inv['code']}", headers=kid)
    assert (await client.post(f"/households/{hid}/budgets", headers=kid, json={"monthly_limit": "1"})).status_code == 403
    w = await client.post(f"/households/{hid}/wishlist", headers=kid, json={"title": "Лего", "price": "30000"})
    assert w.status_code == 201
    wid = w.json()["id"]
    early = await client.post(f"/households/{hid}/wishlist/{wid}/decision", headers=kid, json={"decision": "bought"})
    assert early.status_code == 400 and "Подождите" in early.json()["detail"]
    r = await client.post(f"/households/{hid}/wishlist/{wid}/decision", headers=kid,
                          json={"decision": "refused", "goal_id": gid})
    assert r.status_code == 403
    r = await client.post(f"/households/{hid}/wishlist/{wid}/decision", headers=owner,
                          json={"decision": "refused", "goal_id": gid})
    assert r.status_code == 200 and r.json()["decision"] == "refused"
    wl = (await client.get(f"/households/{hid}/wishlist", headers=kid)).json()
    assert wl["saved_by_refusals"] == "30000.00"
    goals = (await client.get(f"/households/{hid}/goals", headers=kid)).json()
    assert goals[0]["saved"] == "130000.00"

    # чужие не видят
    stranger = await _register(client, "x@example.com")
    assert (await client.get(f"/households/{hid}/goals", headers=stranger)).status_code == 404
