from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import respx
from sqlalchemy import func, select

from app.models import PriceObservation, ProductAlias, ReceiptSource, ReceiptStatus, User
from app.services import analytics
from app.services.accounts import create_household
from app.services.receipts.create import create_receipt
from app.services.receipts.pipeline import process_receipt
from app.services.receipts.summary import receipt_summary
from app.services.tz import as_utc
from tests.conftest import receipt_image

KZ_URL = "https://consumer.ofd1.kz/t/?i=1&f=2&s=4370.00&t=20261130T184200"  # другой ОФД: универсальный путь


async def _setup(session):
    user = User(name="Айгерим", tg_id=1)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    return user, household


async def test_photo_receipt_end_to_end(session, fake_ai):
    user, household = await _setup(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image(), lat=43.24, lon=76.95)
    r = await process_receipt(session, r.id)

    assert r.status == ReceiptStatus.done, r.error or r.review_note
    assert r.source == ReceiptSource.vision
    assert r.total == Decimal("4370.00") and r.currency == "KZT" and r.country == "KZ"
    # 18:42 по Алматы (UTC+5) хранится как 13:42 UTC
    assert as_utc(r.purchased_at) == datetime(2026, 11, 30, 13, 42, tzinfo=UTC)
    assert r.store.chain == "Magnum" and r.store.tax_id == "000740001307"
    assert (r.store.lat, r.store.lon) == (43.24, 76.95)  # геокодер выключен → геолокация устройства
    slugs = [i.category.slug for i in r.items]
    assert slugs == ["food.dairy", "food.bakery", "food.sweets", "food.meat"]
    assert [i.is_impulse for i in r.items] == [False, False, True, False]
    assert fake_ai.calls == ["ReceiptExtraction", "ClassificationResult"]

    obs = await session.scalar(select(func.count(PriceObservation.id)))
    assert obs == 4

    text = receipt_summary(r)
    assert "4 370 ₸" in text and "Magnum" in text and "ккал" in text and "Спонтанные" not in text
    assert "спонтанные покупки: 1 000 ₸" in text
    en = receipt_summary(r, "en")
    assert en.startswith(f"🧾 Receipt #{r.id}: 4 370 ₸ — ") and "• Meat & poultry: 1 800 ₸" in en and "kcal" in en
    assert "Possible impulse purchases: 1 000 ₸" in en
    assert "Позиция: 4" in receipt_summary(r, "kk")

    s = await analytics.summary(session, household.id, datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))
    assert s.total == Decimal("4370") and s.receipts == 1
    assert s.by_category[0].name == "Продукты" and s.by_category[0].amount == Decimal("4370")
    assert s.impulse_total == Decimal("1000")
    # молоко 2 л (1160) + батон 400 г (1040) + шоколад 170 г (918) + филе 900 г (990)
    assert round(s.nutrition.kcal) == 4108
    assert s.nutrition.unhealthy_amount == Decimal("1000")
    assert "30.11.2026 18:42" in text  # в уведомлении — местное время


async def test_evening_purchase_counts_on_local_day(session, fake_ai):
    """Покупка 30 ноября в 23:30 по Алматы — это 18:30 UTC, но в аналитике она 30-го, а не 1-го."""
    user, household = await _setup(session)
    fake_ai.extraction.purchased_at = "2026-11-30T23:30:00"
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    await process_receipt(session, r.id)
    almaty = ZoneInfo("Asia/Almaty")
    december = await analytics.summary(
        session, household.id, datetime(2026, 12, 1, tzinfo=almaty), datetime(2027, 1, 1, tzinfo=almaty)
    )
    assert december.receipts == 0
    points = await analytics.timeseries(
        session, household.id, datetime(2026, 11, 1, tzinfo=almaty), datetime(2026, 12, 1, tzinfo=almaty)
    )
    assert [p.period for p in points] == ["2026-11-30"]


async def test_alias_cache_skips_ai(session, fake_ai):
    user, household = await _setup(session)
    r1 = await create_receipt(session, household.id, user.id, image=receipt_image())
    await process_receipt(session, r1.id)
    fake_ai.extraction.fiscal_id = "FP-222"
    r2 = await create_receipt(session, household.id, user.id, image=receipt_image())
    r2 = await process_receipt(session, r2.id)
    assert r2.status == ReceiptStatus.done
    assert fake_ai.calls.count("ClassificationResult") == 1  # второй раз — из product_aliases
    assert await session.scalar(select(func.count(ProductAlias.id))) == 4


async def test_duplicate_rejected(session, fake_ai):
    user, household = await _setup(session)
    for _ in range(2):
        r = await create_receipt(session, household.id, user.id, image=receipt_image())
        r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.failed and "уже добавлен" in r.error


async def test_total_mismatch_needs_review(session, fake_ai):
    user, household = await _setup(session)
    fake_ai.extraction.total = 9999.0
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.needs_review
    assert "не совпадает" in r.review_note


async def test_not_a_receipt(session, fake_ai):
    user, household = await _setup(session)
    fake_ai.extraction = fake_ai.extraction.model_copy(update={"is_receipt": False, "items": []})
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.failed and "не найден" in r.error


@respx.mock
async def test_qr_on_photo_uses_fiscal_portal(session, fake_ai):
    user, household = await _setup(session)
    page = "<html><body>" + "<p>Чек ОФД: молоко, хлеб, шоколад, филе</p>" * 5 + "</body></html>"
    respx.get(KZ_URL).mock(return_value=httpx.Response(200, text=page))
    r = await create_receipt(session, household.id, user.id, image=receipt_image(KZ_URL))
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.done, (r.error, r.review_note)
    assert r.source == ReceiptSource.qr_ai
    assert r.qr_text == KZ_URL


async def test_qr_only_without_items_asks_for_photo(session, fake_ai):
    user, household = await _setup(session)
    r = await create_receipt(
        session, household.id, user.id, qr_text="t=20261130T1842&s=100.00&fn=1&i=2&fp=3&n=1"
    )
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.failed and "пришлите фото" in r.error


CAFE = dict(
    store_name="КОФЕЙНЯ ТЕСТ", store_chain=None, tax_id=None, address="БУЛЬВАР МИРА 11",
    fiscal_id=None, total=4200.0, purchased_at="2026-12-07T16:46:12",
)


async def test_nonfiscal_duplicate_by_total_and_time(session, fake_ai):
    """Чек кафе без ФП и QR: тот же итог в ту же минуту — дубликат (сфотографировали дважды)."""
    user, household = await _setup(session)
    hid, uid = household.id, user.id
    fake_ai.extraction = fake_ai.extraction.model_copy(update=CAFE)
    first = await process_receipt(session, (await create_receipt(session, hid, uid, image=receipt_image())).id)
    assert first.status in (ReceiptStatus.done, ReceiptStatus.needs_review), first.error
    first_id = first.id
    fake_ai.extraction = fake_ai.extraction.model_copy(update={"purchased_at": "2026-12-07T16:46:40"})
    again = await process_receipt(session, (await create_receipt(session, hid, uid, image=receipt_image())).id)
    assert again.status == ReceiptStatus.failed and f"№{first_id}" in again.error
    # другой заказ на ту же сумму через полчаса — не дубликат
    fake_ai.extraction = fake_ai.extraction.model_copy(update={"purchased_at": "2026-12-07T17:15:00"})
    other = await process_receipt(session, (await create_receipt(session, hid, uid, image=receipt_image())).id)
    assert other.status != ReceiptStatus.failed, other.error


async def test_cityless_address_uses_family_city(session, fake_ai, monkeypatch):
    """«Бульвар Мира 11» без города: ищем в городе, где семья обычно покупает; есть геолокация — берём её."""
    from app.services.geo import stores

    queries = []

    async def fake_geocode(address, country, http):
        queries.append(address)
        return 43.2, 76.9

    monkeypatch.setattr(stores, "geocode", fake_geocode)
    user, household = await _setup(session)
    await process_receipt(session, (await create_receipt(session, household.id, user.id, image=receipt_image())).id)
    assert queries == ["г. Алматы, пр. Абая, 150"]  # обычный чек Magnum с городом

    fake_ai.extraction = fake_ai.extraction.model_copy(update=CAFE)
    cafe = await process_receipt(session, (await create_receipt(session, household.id, user.id, image=receipt_image())).id)
    assert queries[-1] == "БУЛЬВАР МИРА 11, Алматы" and cafe.store.address == "БУЛЬВАР МИРА 11"

    fake_ai.extraction = fake_ai.extraction.model_copy(update={**CAFE, "store_name": "Другое кафе", "total": 990.0})
    r = await create_receipt(session, household.id, user.id, image=receipt_image(), lat=49.8, lon=73.1)
    r = await process_receipt(session, r.id)
    assert len(queries) == 2 and (r.store.lat, r.store.lon) == (49.8, 73.1)  # геолокация телефона, без поиска
