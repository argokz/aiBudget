"""Список покупок, остаток лимита → копилка, еженедельный отчёт."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.main import app
from app.models import Budget, ContributionSource, Report, SavingsGoal, ShoppingListItem, User
from app.services import analytics, notify, scheduled
from app.services.accounts import create_household
from app.services.ai.client import AIError
from app.services.budgets import Month, month_leftover, transfer_leftover
from app.services.categories import categories_by_slug
from app.services.goals import GoalError
from app.services.receipts.create import create_receipt
from app.services.receipts.pipeline import process_receipt
from app.services.receipts.summary import receipt_summary
from app.services.reports import (
    build_weekly_report,
    last_full_week,
    period_title,
    report_content,
    report_text,
    report_versions,
)
from app.services.shopping import matches
from tests.conftest import receipt_image
from tests.test_money import _receipt

ALMATY = ZoneInfo("Asia/Almaty")


async def _family(session):
    user = User(name="Айгерим", tg_id=111)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    return user, household


# ---------------- Список покупок ----------------


@pytest.mark.parametrize(
    ("title", "candidates", "expected"),
    [
        ("молоко", ["МОЛОКО ПРОСТОКВАШИНО 3.2% 1Л", "молоко"], True),
        ("яблоко", ["яблоки"], True),
        ("хлеб", ["ХЛЕБ БАТОН НАРЕЗНОЙ", "батон"], True),
        ("сок", ["СОКИ"], True),
        ("куриное филе", ["ФИЛЕ КУРИНОЕ ОХЛ"], True),
        ("молоко", ["ШОКОЛАД МОЛОЧНЫЙ", "шоколад молочный"], False),
        ("сыр", ["СЫРОК ГЛАЗИРОВАННЫЙ", "сырок"], False),
        ("сок", ["СОСИСКИ"], False),
    ],
)
def test_matching(title, candidates, expected):
    assert matches(title, candidates) is expected


async def test_receipt_checks_off_list_and_marks_unplanned(session, fake_ai):
    user, household = await _family(session)
    for t in ("молоко", "хлеб", "яйца"):
        session.add(ShoppingListItem(household_id=household.id, title=t, added_by=user.id))
    await session.commit()

    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)

    planned = {i.raw_name: i.planned for i in r.items}
    assert planned == {
        "МОЛОКО ПРОСТОКВАШИНО 3.2% 1Л": True,
        "ХЛЕБ БАТОН НАРЕЗНОЙ": True,
        "ШОКОЛАД ALPEN GOLD 85Г": False,
        "ФИЛЕ КУРИНОЕ ОХЛ": False,
    }
    items = {i.title: i for i in (await session.scalars(select(ShoppingListItem))).all()}
    assert items["молоко"].checked_at is not None and items["хлеб"].checked_at is not None
    assert items["яйца"].checked_at is None  # яиц в чеке не было — остаются в списке
    assert "Не из списка покупок: 2 800 ₸" in receipt_summary(r)

    s = await analytics.summary(session, household.id, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC))
    assert s.unplanned_total == Decimal("2800")


async def test_no_list_means_planned_unknown(session, fake_ai):
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    assert {i.planned for i in r.items} == {None}
    assert "Не из списка" not in receipt_summary(r)


async def test_planned_sweets_are_not_impulse(session, fake_ai):
    user, household = await _family(session)
    session.add(ShoppingListItem(household_id=household.id, title="шоколад", added_by=user.id))
    await session.commit()
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    choc = next(i for i in r.items if "ШОКОЛАД" in i.raw_name)
    assert choc.planned is True and choc.is_impulse is False  # шоколад купили по списку — это не спонтанно


# ---------------- Остаток лимита ----------------


async def _goal(session, household, name="Отпуск"):
    goal = SavingsGoal(household_id=household.id, name=name, target_amount=Decimal(500000), contributions=[])
    session.add(goal)
    await session.flush()
    return goal


async def test_leftover_total_budget(session):
    user, household = await _family(session)
    cats = await categories_by_slug(session)
    session.add_all([
        Budget(household_id=household.id, category_id=None, monthly_limit=Decimal(100000)),
        Budget(household_id=household.id, category_id=cats["food"].id, monthly_limit=Decimal(50000)),
    ])
    await session.commit()
    await _receipt(session, household, user, datetime(2026, 11, 10, 12, tzinfo=ALMATY), [("food.meat", 30000)])
    nov = Month(2026, 11)
    left = await month_leftover(session, household, nov)
    assert left.amount == Decimal("70000.00") and left.transferred is None  # по общему лимиту

    goal = await _goal(session, household)
    now = datetime(2026, 12, 1, 12, tzinfo=ALMATY)
    with pytest.raises(GoalError, match="до 70"):
        await transfer_leftover(session, household, nov, goal, user.id, Decimal(80000), now=now)
    with pytest.raises(GoalError, match="закончится"):
        await transfer_leftover(session, household, Month(2026, 12), goal, user.id, now=now)
    done = await transfer_leftover(session, household, nov, goal, user.id, now=now)
    assert done.transferred == Decimal("70000.00")
    assert goal.contributions[-1].source == ContributionSource.leftover and goal.contributions[-1].period == "2026-11"
    await session.commit()
    with pytest.raises(GoalError, match="уже отправлен"):
        await transfer_leftover(session, household, nov, goal, user.id, now=now)
    assert (await month_leftover(session, household, nov)).transferred == Decimal("70000.00")


async def test_leftover_category_budgets_without_double_count(session):
    user, household = await _family(session)
    cats = await categories_by_slug(session)
    session.add_all([
        Budget(household_id=household.id, category_id=cats["food"].id, monthly_limit=Decimal(50000)),
        Budget(household_id=household.id, category_id=cats["food.sweets"].id, monthly_limit=Decimal(5000)),
        Budget(household_id=household.id, category_id=cats["cafe"].id, monthly_limit=Decimal(20000)),
    ])
    await session.commit()
    await _receipt(session, household, user, datetime(2026, 11, 10, 12, tzinfo=ALMATY),
                   [("food.sweets", 2000), ("food.meat", 18000), ("cafe", 25000)])
    left = await month_leftover(session, household, Month(2026, 11))
    # «Продукты»: 50000 − 20000 = 30000; «Сладости» входят в «Продукты» — не считаем дважды; кафе в минусе → 0
    assert left.amount == Decimal("30000.00")


# ---------------- Еженедельный отчёт ----------------


def test_week_helpers():
    now = datetime(2026, 12, 3, 10, tzinfo=ALMATY)  # четверг
    assert last_full_week(now, ALMATY) == (date(2026, 11, 23), date(2026, 11, 30))
    assert period_title(date(2026, 11, 23), date(2026, 11, 30)) == "23–29 ноября"
    assert period_title(date(2026, 11, 30), date(2026, 12, 7)) == "30 ноября – 6 декабря"


async def test_weekly_report_with_ai_and_cache(session, fake_ai):
    user, household = await _family(session)
    await _receipt(session, household, user, datetime(2026, 11, 25, 12, tzinfo=ALMATY),
                   [("food.sweets", 4000), ("food.meat", 10000)])
    await _receipt(session, household, user, datetime(2026, 11, 18, 12, tzinfo=ALMATY), [("food.meat", 8000)])
    now = datetime(2026, 12, 1, 10, tzinfo=ALMATY)

    report = await build_weekly_report(session, household, now)
    assert report.ai and report.period_start == date(2026, 11, 30) - timedelta(days=7)
    facts = report.data["facts"]
    assert facts["total"] == 14000 and facts["prev_week_total"] == 8000 and facts["change_vs_prev_week_pct"] == 75.0
    assert facts["impulse_total"] == 0  # в тестовых чеках impulse не выставлен
    # в Claude уходят только агрегаты — без имён членов семьи
    sent = fake_ai.report_inputs[0]
    assert "Айгерим" not in sent and '"total": 14000' in sent
    text = report_text(report, "KZT")
    assert text.startswith("📅 Неделя 23–29 ноября") and "≈ 3 000 ₸ в месяц" in text

    again = await build_weekly_report(session, household, now)
    assert again.id == report.id and len(fake_ai.report_inputs) == 1  # второй раз ИИ не вызываем

    # другой язык семьи — дописываем одну версию, русскую не трогаем
    en = await build_weekly_report(session, household, now, lang="en")
    assert en.id == report.id and len(fake_ai.report_inputs) == 2
    assert fake_ai.report_inputs[1].startswith("Write every text field in English")
    assert set(report_versions(en)) == {"ru", "en"}
    assert report_text(en, "KZT", "en").startswith("📅 Week of 23–29 Nov") and "(≈ 3 000 ₸ a month)" in report_text(en, "KZT", "en")
    await build_weekly_report(session, household, now, lang="en")
    assert len(fake_ai.report_inputs) == 2


async def test_weekly_report_fallback_without_ai(session, fake_ai):
    user, household = await _family(session)
    fake_ai.report_error = AIError("нет ключа")
    await _receipt(session, household, user, datetime(2026, 11, 25, 12, tzinfo=ALMATY), [("food.meat", 10000)])
    report = await build_weekly_report(session, household, datetime(2026, 12, 1, 10, tzinfo=ALMATY))
    assert report.ai is False and "Неделя: 10 000 ₸" in report_content(report, "ru")[0].headline
    # шаблон на другом языке — без ИИ, по сохранённым цифрам
    kk, used_ai = report_content(report, "kk")
    assert not used_ai and kk.headline == "Апта: 10 000 ₸" and "«Ет және құс»" in kk.summary


async def test_empty_week_skips_ai(session, fake_ai):
    user, household = await _family(session)
    report = await build_weekly_report(session, household, datetime(2026, 12, 1, 10, tzinfo=ALMATY))
    assert "чеков не было" in report_content(report, "ru")[0].headline and fake_ai.report_inputs == []
    assert report_content(report, "en")[0].headline == "No receipts last week"


async def test_scheduled_jobs_send_once(session, fake_ai, monkeypatch):
    user, household = await _family(session)
    cats = await categories_by_slug(session)
    session.add(Budget(household_id=household.id, category_id=None, monthly_limit=Decimal(100000)))
    await _goal(session, household)
    await session.commit()
    now = datetime.now(UTC)
    tz_now = now.astimezone(ALMATY)
    last_week = tz_now - timedelta(days=tz_now.weekday() + 3)
    await _receipt(session, household, user, last_week, [("food.meat", 10000)])
    prev_month = tz_now.replace(day=1) - timedelta(days=2)
    await _receipt(session, household, user, prev_month, [("food.meat", 10000)])
    assert cats  # категории засеяны

    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append(text)
        return True

    monkeypatch.setattr(scheduled, "send_telegram", fake_send)
    monkeypatch.setattr(notify, "send_telegram", fake_send)

    assert await scheduled.run_weekly_reports(now) == 1
    assert await scheduled.run_weekly_reports(now) == 0  # повторно не отправляем
    assert (await session.scalar(select(Report))).sent_at is not None

    assert await scheduled.run_month_start_nudges(now) == 1
    spent_prev_month = 20000 if last_week.month == prev_month.month else 10000
    expected = f"{100000 - spent_prev_month:,}".replace(",", " ")
    assert f"осталось {expected} ₸" in sent[-1] and "/leftover" in sent[-1]


# ---------------- API ----------------


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _register(client, email: str) -> dict:
    r = await client.post("/auth/register", json={"email": email, "password": "password123", "name": email[:3]})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_stage5_api(client, fake_ai):
    owner = await _register(client, "owner@example.com")
    hid = (await client.get("/households", headers=owner)).json()[0]["id"]

    r = await client.post(f"/households/{hid}/shopping-list", headers=owner, json={"titles": ["молоко, хлеб", "яйца"]})
    assert r.status_code == 201 and [i["title"] for i in r.json()] == ["молоко", "хлеб", "яйца"]
    first = r.json()[0]["id"]
    r = await client.patch(f"/households/{hid}/shopping-list/{first}", headers=owner, json={"checked": True})
    assert [i["title"] for i in r.json()] == ["хлеб", "яйца", "молоко"]  # вычеркнутое — в конце
    assert r.json()[-1]["checked"] is True
    assert (await client.post(f"/households/{hid}/shopping-list/clear-checked", headers=owner)).status_code == 204
    assert len((await client.get(f"/households/{hid}/shopping-list", headers=owner)).json()) == 2

    left = await client.get(f"/households/{hid}/budgets/leftover", headers=owner)
    assert left.status_code == 200 and left.json()["amount"] == "0.00" and len(left.json()["month"]) == 7
    goal = (await client.post(f"/households/{hid}/goals", headers=owner,
                              json={"name": "Отпуск", "target_amount": "100000"})).json()
    bad = await client.post(f"/households/{hid}/budgets/leftover", headers=owner,
                            json={"month": left.json()["month"], "goal_id": goal["id"]})
    assert bad.status_code == 400

    rep = await client.post(f"/households/{hid}/reports/weekly", headers=owner)
    assert rep.status_code == 200 and "чеков не было" in rep.json()["headline"]
    assert len((await client.get(f"/households/{hid}/reports", headers=owner)).json()) == 1

    inv = (await client.post(f"/households/{hid}/invites", headers=owner, json={"role": "child"})).json()
    kid = await _register(client, "kid@example.com")
    await client.post(f"/households/join/{inv['code']}", headers=kid)
    assert (await client.post(f"/households/{hid}/shopping-list", headers=kid, json={"titles": ["сок"]})).status_code == 201
    assert (await client.post(f"/households/{hid}/reports/weekly?regenerate=true", headers=kid)).status_code == 403
