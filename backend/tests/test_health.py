"""Питание: норма калорий, дневник, рецепты, советы по замене."""

from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import select

from app.main import app
from app.models import Activity, HealthProfile, Sex, SwapTipLog, User, WeightGoal
from app.services import notify
from app.services.accounts import create_household
from app.services.nutrition.diary import entry_from_product, guess_meal
from app.services.nutrition.swaps import push_tip_for_receipt, tips_for_items
from app.services.nutrition.targets import compute_targets
from app.services.receipts import queue
from app.services.receipts.create import create_receipt
from app.services.receipts.pipeline import process_receipt
from tests.conftest import receipt_image

TODAY = date(2026, 12, 3)


def _profile(**kw) -> HealthProfile:
    base = dict(sex=Sex.female, birth_year=1992, height_cm=165, activity=Activity.light,
                goal=WeightGoal.lose, target_weight_kg=60, pace_kg_week=0.5, tips_enabled=True)
    return HealthProfile(**{**base, **kw})


# ---------------- Норма ----------------


def test_targets_lose_weight():
    t = compute_targets(_profile(), 72, TODAY)
    assert t.ready and t.age == 34 and t.bmi == 26.4 and t.bmi_category == "избыточный вес"
    assert t.bmr == 1420 and t.tdee == 1953
    assert t.kcal == 1560  # дефицит ограничен 20% расхода
    assert t.protein_g == 115 and t.fat_g == 52 and t.carbs_g == 158
    assert t.weeks_to_target == 34
    assert any("Темп снижен" in w for w in t.warnings)


def test_targets_maintain_and_gain():
    t = compute_targets(_profile(goal=WeightGoal.maintain), 72, TODAY)
    assert t.kcal == 1950 and t.warnings == []
    g = compute_targets(_profile(sex=Sex.male, height_cm=180, goal=WeightGoal.gain, target_weight_kg=75,
                                 pace_kg_week=1.0), 65, TODAY)
    assert g.kcal == 2550 and g.weeks_to_target == 34  # профицит не больше 15%


def test_targets_safety_rules():
    teen = compute_targets(_profile(birth_year=2012), 70, TODAY)
    assert teen.goal == WeightGoal.maintain and any("педиатр" in w for w in teen.warnings)

    thin = compute_targets(_profile(target_weight_kg=45), 50, TODAY)  # ИМТ 18.4
    assert thin.goal == WeightGoal.maintain and any("нижней границы" in w for w in thin.warnings)

    low_target = compute_targets(_profile(target_weight_kg=45), 70, TODAY)
    assert any("Безопасный минимум" in w and "51 кг" in w for w in low_target.warnings)

    small = compute_targets(_profile(height_cm=150, birth_year=1950, activity=Activity.sedentary, pace_kg_week=1), 60, TODAY)
    assert small.kcal == 1200 and any("1200" in w for w in small.warnings)

    missing = compute_targets(None, None, TODAY)
    assert not missing.ready and missing.missing == ["пол", "год рождения", "рост", "вес"]


def test_guess_meal():
    assert guess_meal(datetime(2026, 12, 3, 8)).value == "breakfast"
    assert guess_meal(datetime(2026, 12, 3, 13)).value == "lunch"
    assert guess_meal(datetime(2026, 12, 3, 19)).value == "dinner"
    assert guess_meal(datetime(2026, 12, 3, 23)).value == "snack"


# ---------------- Советы по замене ----------------


async def _family_with_receipt(session):
    user = User(name="Айгерим", tg_id=111)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    return user, household, r


async def test_swap_tips_and_cooldown(session, fake_ai):
    user, _, r = await _family_with_receipt(session)
    tips = tips_for_items(r.items)
    assert [t.topic for t in tips] == ["sweets"]  # шоколад; молоко, хлеб и курица — без советов
    assert tips[0].kcal == 918 and tips[0].sugar_g == 88

    text = await push_tip_for_receipt(session, r, user.id)
    assert text.startswith("🥗 В покупке «Шоколад Alpen Gold 85 г» — ~918 ккал и ~88 г сахара.")
    assert "/tips off" in text
    assert await push_tip_for_receipt(session, r, user.id) is None  # не чаще раза в неделю

    log = await session.scalar(select(SwapTipLog))
    log.sent_at = datetime(2020, 1, 1, tzinfo=UTC)
    await session.commit()
    session.add(HealthProfile(user_id=user.id, tips_enabled=False))
    await session.commit()
    assert await push_tip_for_receipt(session, r, user.id) is None  # пользователь отключил советы


async def test_receipt_notification_has_tip(session, fake_ai, monkeypatch):
    user = User(name="Айгерим", tg_id=111)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append(text)
        return True

    monkeypatch.setattr(queue, "send_telegram", fake_send)
    monkeypatch.setattr(notify, "send_telegram", fake_send)
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    await queue.run_and_notify(r.id)
    assert "🥗 В покупке «Шоколад" in sent[-1]


def test_entry_from_product_requires_nutrition():
    from app.models import Product

    p = Product(id=1, name="Молоко 1 л", generic_name="молоко", is_food=True, kcal_100g=58, protein_100g=3,
                fat_100g=3.2, carbs_100g=4.7)
    e = entry_from_product(p, 250)
    assert e["kcal"] == 145.0 and e["protein_g"] == 7.5
    with pytest.raises(ValueError):
        entry_from_product(Product(id=2, name="Мыло", generic_name="мыло", is_food=False), 100)


# ---------------- API ----------------


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _register(client, email: str) -> dict:
    r = await client.post("/auth/register", json={"email": email, "password": "password123", "name": email[:3]})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_health_api(client, fake_ai, monkeypatch):
    from app.api import receipts as receipts_api

    async def sync_enqueue(receipt_id: int, notify: bool = True):
        await queue.run_and_notify(receipt_id, notify=False)

    monkeypatch.setattr(receipts_api, "enqueue_receipt", sync_enqueue)
    me = await _register(client, "me@example.com")
    hid = (await client.get("/households", headers=me)).json()[0]["id"]

    empty = (await client.get("/me/health/profile", headers=me)).json()
    assert empty["targets"]["ready"] is False and "рост" in empty["targets"]["missing"]
    r = await client.put("/me/health/profile", headers=me, json={
        "sex": "female", "birth_year": 1992, "height_cm": 165, "activity": "light", "goal": "lose",
        "target_weight_kg": 60, "pace_kg_week": 0.5, "weight_kg": 72,
    })
    assert r.status_code == 200, r.text
    assert r.json()["targets"]["kcal"] == 1560 and r.json()["weight_kg"] == 72
    hist = (await client.post("/me/health/weight", headers=me, json={"weight_kg": 71.4})).json()
    assert [w["weight_kg"] for w in hist] == [71.4]  # тот же день — запись обновилась

    # оценка по описанию: не сохраняется, пока клиент не подтвердит
    est = (await client.post("/me/health/estimate", headers=me, json={"text": "тарелка плова и чай"})).json()
    assert [i["title"] for i in est["items"]] == ["Плов", "Чай с сахаром"]
    day = (await client.get("/me/health/diary", headers=me)).json()
    assert day["entries"] == []
    for item in est["items"]:
        r = await client.post("/me/health/diary", headers=me, json={**item, "source": "ai", "meal": "lunch"})
        assert r.status_code == 201
    day = r.json()
    assert day["kcal"] == 640 and day["by_meal"] == {"lunch": 640} and day["targets"]["kcal"] == 1560

    # из купленного
    await client.post(f"/households/{hid}/receipts", headers=me, files={"file": ("c.jpg", receipt_image(), "image/jpeg")})
    pantry = (await client.get(f"/households/{hid}/pantry", headers=me)).json()
    milk = next(p for p in pantry if p["generic_name"] == "молоко")
    r = await client.post("/me/health/diary/product", headers=me,
                          json={"product_id": milk["product_id"], "grams": 200, "meal": "breakfast"})
    assert r.status_code == 201 and r.json()["kcal"] == 756.0
    entry_id = r.json()["entries"][-1]["id"]

    # дневник личный
    other = await _register(client, "other@example.com")
    assert (await client.delete(f"/me/health/diary/{entry_id}", headers=other)).status_code == 404
    assert (await client.get("/me/health/diary", headers=other)).json()["entries"] == []
    assert (await client.delete(f"/me/health/diary/{entry_id}", headers=me)).status_code == 204

    # советы в карточке чека
    rid = (await client.get(f"/households/{hid}/receipts", headers=me)).json()[0]["id"]
    tips = (await client.get(f"/households/{hid}/receipts/{rid}", headers=me)).json()["tips"]
    assert len(tips) == 1 and "Шоколад" in tips[0]

    # рецепты: кэш на день
    assert (await client.get(f"/households/{hid}/recipes", headers=me)).json()["recipes"] == []
    rec = await client.post(f"/households/{hid}/recipes", headers=me)
    assert rec.status_code == 200 and rec.json()["recipes"][0]["title"] == "Курица с гречкой"
    sent = fake_ai.recipe_inputs[0]
    assert "куриное филе" in sent and "шоколад" not in sent  # вредное в основу рецептов не отдаём
    again = (await client.get(f"/households/{hid}/recipes", headers=me)).json()
    assert again["recipes"][0]["title"] == "Курица с гречкой" and len(fake_ai.recipe_inputs) == 1

    # на другом языке рецепты составляются отдельно (и один раз), советы и оценка еды — тоже на нём
    en = {**me, "Accept-Language": "en-US,en;q=0.9"}
    assert (await client.get(f"/households/{hid}/recipes", headers=en)).json()["recipes"] == []
    assert (await client.post(f"/households/{hid}/recipes", headers=en)).status_code == 200
    assert fake_ai.recipe_inputs[1].startswith("Write every text field in English") and len(fake_ai.recipe_inputs) == 2
    assert len((await client.get(f"/households/{hid}/recipes", headers=en)).json()["recipes"]) == 1
    assert (await client.get(f"/households/{hid}/recipes", headers=me)).json()["recipes"][0]["title"] == "Курица с гречкой"
    tips_en = (await client.get(f"/households/{hid}/receipts/{rid}", headers=en)).json()["tips"]
    assert tips_en[0].startswith("🥗 In “") and "Craving something sweet?" in tips_en[0]
    await client.post("/me/health/estimate", headers=en, json={"text": "pilaf"})
    assert fake_ai.food_inputs[-1].startswith("Write every text field in English")


async def test_recipes_without_food(client, fake_ai):
    me = await _register(client, "me@example.com")
    hid = (await client.get("/households", headers=me)).json()[0]["id"]
    r = await client.post(f"/households/{hid}/recipes", headers=me)
    assert r.status_code == 400 and fake_ai.recipe_inputs == []
