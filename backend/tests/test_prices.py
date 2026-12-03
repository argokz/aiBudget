"""Где дешевле: свои магазины, анонимные данные сообщества, экономия, подсказки к списку покупок."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.main import app
from app.models import Household, Product, Receipt, ReceiptItem, ReceiptStatus, ShoppingListItem, Store, User
from app.services.accounts import create_household
from app.services.categories import categories_by_slug
from app.services.prices.compare import product_offers, savings_opportunities, shopping_hints
from app.services.prices.observations import record_observations
from app.services.reports import collect_facts, last_full_week
from app.services.tz import country_tz


async def _world(session):
    cats = await categories_by_slug(session)
    milk = Product(name="Молоко 3.2% 1 л", generic_name="молоко", category_id=cats["food.dairy"].id, is_food=True)
    magnum = Store(name="Magnum", chain="Magnum", lat=43.238, lon=76.889)
    small = Store(name="Small", chain="Small", lat=43.224, lon=76.873)
    galmart = Store(name="Galmart", chain="Galmart", lat=43.218, lon=76.927)
    session.add_all([milk, magnum, small, galmart])
    await session.commit()
    return milk, magnum, small, galmart


async def _family(session, name: str):
    user = User(name=name)
    session.add(user)
    await session.flush()
    return user, await create_household(session, user, name)


async def _buy(session, household, user, store, product, price: int, qty: int = 1, days_ago: int = 5):
    r = Receipt(household_id=household.id, user_id=user.id, store_id=store.id, status=ReceiptStatus.done,
                currency="KZT", purchased_at=datetime.now(UTC) - timedelta(days=days_ago))
    r.items.append(ReceiptItem(raw_name=product.name, quantity=Decimal(qty), unit="pcs", unit_price=Decimal(price),
                               total=Decimal(price * qty), product_id=product.id, category_id=product.category_id))
    r.total = Decimal(price * qty)
    session.add(r)
    await session.flush()
    await record_observations(session, r)
    await session.commit()


async def test_offers_own_and_community(session):
    milk, magnum, small, galmart = await _world(session)
    user, home = await _family(session, "Мы")
    await _buy(session, home, user, magnum, milk, 700, qty=4)
    await _buy(session, home, user, small, milk, 600, qty=2)

    offers = await product_offers(session, home, milk.id)
    assert [(o.store_name, o.price, o.source) for o in offers] == [
        ("Small", Decimal("600.00"), "mine"), ("Magnum", Decimal("700.00"), "mine"),
    ]

    # Galmart: 2 семьи — мало для анонимности, не показываем
    for name in ("А", "Б"):
        u, h = await _family(session, name)
        await _buy(session, h, u, galmart, milk, 550)
    assert "Galmart" not in [o.store_name for o in await product_offers(session, home, milk.id)]

    u, h = await _family(session, "В")
    await _buy(session, h, u, galmart, milk, 550)
    offers = await product_offers(session, home, milk.id, near=(43.238, 76.889))
    assert offers[0].store_name == "Galmart" and offers[0].source == "community" and offers[0].observations == 0
    assert offers[0].distance_km == pytest.approx(3.6, abs=0.3)
    assert next(o for o in offers if o.store_name == "Magnum").distance_km == 0


async def test_savings_and_hints(session):
    milk, magnum, small, _ = await _world(session)
    user, home = await _family(session, "Мы")
    await _buy(session, home, user, magnum, milk, 700, qty=4)
    await _buy(session, home, user, small, milk, 600, qty=2)

    [s] = await savings_opportunities(session, home)
    assert s.product_name == "Молоко 3.2% 1 л" and s.best.store_name == "Small"
    assert s.paid_avg == Decimal("666.67") and s.diff_pct == 10.0
    assert s.monthly_qty == 3.0 and s.monthly_saving == Decimal("200.01")

    session.add_all([
        ShoppingListItem(household_id=home.id, title="молоко"),
        ShoppingListItem(household_id=home.id, title="хлеб"),
    ])
    await session.commit()
    hints = await shopping_hints(session, home)
    assert list(hints.values()) == ["дешевле в Small — 600 ₸ (вы платили ~667 ₸)"]

    facts = await collect_facts(session, home, *last_full_week(datetime.now(UTC), country_tz("KZ")))
    assert facts["cheaper_elsewhere"][0]["cheaper_store"] == "Small"


async def test_small_difference_is_not_a_saving(session):
    milk, magnum, small, _ = await _world(session)
    user, home = await _family(session, "Мы")
    await _buy(session, home, user, magnum, milk, 600)
    await _buy(session, home, user, small, milk, 590)  # 1–2% — не повод ехать в другой магазин
    assert await savings_opportunities(session, home) == []


async def test_prices_api(session):
    milk, magnum, small, _ = await _world(session)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/auth/register", json={"email": "a@b.kz", "password": "password123", "name": "А"})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        hid = (await client.get("/households", headers=h)).json()[0]["id"]
        user = await session.get(User, 1)
        home = await session.get(Household, hid)
        await _buy(session, home, user, magnum, milk, 700, qty=4)
        await _buy(session, home, user, small, milk, 600, qty=2)
        await client.post(f"/households/{hid}/shopping-list", headers=h, json={"titles": ["молоко"]})

        sav = (await client.get(f"/households/{hid}/prices/savings", headers=h)).json()
        assert sav["total_monthly"] == "200.01" and sav["items"][0]["best"]["store_name"] == "Small"
        prices = (await client.get(f"/households/{hid}/products/{milk.id}/prices", headers=h,
                                   params={"lat": 43.238, "lon": 76.889})).json()
        assert [s["store_name"] for s in prices["stores"]] == ["Small", "Magnum"]
        assert prices["stores"][1]["distance_km"] == 0
        items = (await client.get(f"/households/{hid}/shopping-list", headers=h)).json()
        assert items[0]["price_hint"].startswith("дешевле в Small")
