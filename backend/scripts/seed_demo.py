"""Демо-данные для разработки интерфейса без вызовов Claude.

    .venv/bin/python -m scripts.seed_demo

Создаёт пользователя demo@aibudget.kz (пароль demo12345) и ~20 чеков за последний месяц.
"""

import asyncio
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.db import SessionLocal
from app.models import (
    Budget,
    HouseholdMember,
    Product,
    Receipt,
    ReceiptItem,
    ReceiptSource,
    ReceiptStatus,
    SavingsGoal,
    ShoppingListItem,
    Store,
    User,
    WishDecision,
    WishlistItem,
)
from app.services.goals import contribute
from app.security import hash_password
from app.services.accounts import create_household
from app.services.categories import categories_by_slug, seed_categories
from app.services.prices.observations import record_observations

EMAIL, PASSWORD = "demo@aibudget.kz", "demo12345"

# name, generic, category, unit, weight_g, price, kcal, p, f, c, health, reasons
PRODUCTS = [
    ("Молоко 3.2% 1 л", "молоко", "food.dairy", "pcs", 1000, 650, 58, 3, 3.2, 4.7, 4, []),
    ("Кефир 2.5% 900 мл", "кефир", "food.dairy", "pcs", 900, 590, 50, 2.9, 2.5, 4, 5, []),
    ("Яйца С1 10 шт", "яйца", "food.dairy", "pcs", 550, 890, 157, 12.7, 11.5, 0.7, 5, []),
    ("Батон нарезной", "батон", "food.bakery", "pcs", 400, 270, 260, 7.5, 3, 51, 3, []),
    ("Филе куриное охлаждённое", "куриное филе", "food.meat", "kg", None, 2000, 110, 23, 1.2, 0, 5, []),
    ("Говядина вырезка", "говядина", "food.meat", "kg", None, 4800, 158, 22, 7, 0, 5, []),
    ("Огурцы", "огурцы", "food.vegetables", "kg", None, 900, 15, 0.8, 0.1, 2.8, 5, []),
    ("Помидоры", "помидоры", "food.vegetables", "kg", None, 1100, 20, 1.1, 0.2, 3.7, 5, []),
    ("Яблоки Апорт", "яблоки", "food.fruits", "kg", None, 750, 47, 0.4, 0.4, 9.8, 5, []),
    ("Гречка 900 г", "гречка", "food.grains", "pcs", 900, 720, 313, 12.6, 3.3, 62, 5, []),
    ("Шоколад молочный 85 г", "шоколад молочный", "food.sweets", "pcs", 85, 500, 540, 6, 30, 58, 1, ["sugar"]),
    ("Чипсы 140 г", "чипсы", "food.snacks", "pcs", 140, 950, 530, 6, 32, 53, 1, ["fried", "high_salt"]),
    ("Кола 1.5 л", "кола", "food.drinks", "pcs", 1500, 690, 42, 0, 0, 10.6, 1, ["sugar"]),
    ("Чай чёрный 100 пак.", "чай чёрный", "food.tea_coffee", "pcs", 200, 1400, None, None, None, None, None, []),
    ("Средство для посуды 500 мл", "средство для посуды", "household", "pcs", None, 850, None, None, None, None, None, []),
    ("Зубная паста 100 мл", "зубная паста", "hygiene", "pcs", None, 1200, None, None, None, None, None, []),
]
STORES = [
    ("Magnum", "ТОО Magnum Cash&Carry", "000740001307", "г. Алматы, пр. Абая, 150", 43.2389, 76.8897),
    ("Small", "ТОО Small", "051140002271", "г. Алматы, ул. Жандосова, 58", 43.2245, 76.8735),
    ("Galmart", "ТОО Galmart", "120540010101", "г. Алматы, пр. Аль-Фараби, 77/8", 43.2185, 76.9275),
]


async def main() -> None:
    random.seed(42)
    async with SessionLocal() as session:
        await seed_categories(session)
        existing = await session.scalar(select(User).where(User.email == EMAIL))
        if existing:
            hid = await session.scalar(select(HouseholdMember.household_id).where(HouseholdMember.user_id == existing.id))
            await seed_money(session, hid, existing.id)
            print(f"Демо-пользователь уже есть: {EMAIL} / {PASSWORD}")
            return
        cats = await categories_by_slug(session)
        user = User(email=EMAIL, password_hash=hash_password(PASSWORD), name="Демо")
        session.add(user)
        await session.flush()
        household = await create_household(session, user, "Демо-семья")

        products = []
        for name, generic, cat, unit, w, price, kcal, p, f, c, hs, bad in PRODUCTS:
            prod = Product(
                name=name, generic_name=generic, category_id=cats[cat].id, is_food=cats[cat].is_food,
                net_weight_g=w, kcal_100g=kcal, protein_100g=p, fat_100g=f, carbs_100g=c,
                health_score=hs, unhealthy_reasons=bad, nutrition_source="manual",
            )
            session.add(prod)
            products.append((prod, unit, price, cats[cat]))
        stores = []
        for chain, name, tax_id, addr, lat, lon in STORES:
            store = Store(chain=chain, name=name, tax_id=tax_id, address=addr, country="KZ", lat=lat, lon=lon)
            session.add(store)
            stores.append(store)
        await session.flush()

        tz = ZoneInfo("Asia/Almaty")
        now = datetime.now(UTC).astimezone(tz)
        for n in range(20):
            when = (now - timedelta(days=random.randint(0, 30))).replace(
                hour=random.randint(9, 22), minute=random.randint(0, 59)
            )
            store = random.choice(stores)
            receipt = Receipt(
                household_id=household.id, user_id=user.id, store_id=store.id, purchased_at=when.astimezone(UTC),
                currency="KZT", country="KZ", source=ReceiptSource.vision, status=ReceiptStatus.done,
                fiscal_id=f"DEMO-{n}",
            )
            for pos, (prod, unit, price, cat) in enumerate(random.sample(products, random.randint(3, 8))):
                qty = Decimal(str(round(random.uniform(0.4, 1.6), 3))) if unit == "kg" else Decimal(random.randint(1, 3))
                unit_price = Decimal(price) * Decimal(str(round(random.uniform(0.92, 1.1), 2)))
                receipt.items.append(ReceiptItem(
                    position=pos, raw_name=prod.name.upper(), quantity=qty, unit=unit,
                    unit_price=unit_price.quantize(Decimal("0.01")),
                    total=(unit_price * qty).quantize(Decimal("1")),
                    product_id=prod.id, category_id=cat.id, is_impulse=cat.impulse_prone,
                ))
            receipt.total = sum((i.total for i in receipt.items), Decimal(0))
            session.add(receipt)
            await session.flush()
            await record_observations(session, receipt)
        await session.commit()
        await seed_money(session, household.id, user.id)
    print(f"Готово: {EMAIL} / {PASSWORD}")


async def seed_money(session, household_id: int, user_id: int) -> None:
    """Лимиты, копилки и желания (если их ещё нет)."""
    if await session.scalar(select(Budget).where(Budget.household_id == household_id)):
        return
    cats = await categories_by_slug(session)
    for slug, limit in ((None, 250000), ("food", 120000), ("food.sweets", 8000), ("hygiene", 15000)):
        session.add(Budget(household_id=household_id, category_id=cats[slug].id if slug else None,
                           monthly_limit=Decimal(limit)))
    today = datetime.now(UTC).date()
    vacation = SavingsGoal(household_id=household_id, name="Отпуск на Иссык-Куле", emoji="🏖",
                           target_amount=Decimal(600000), deadline=today.replace(year=today.year + 1, month=6, day=1),
                           created_by=user_id, contributions=[])
    cushion = SavingsGoal(household_id=household_id, name="Подушка безопасности", emoji="🛡",
                          target_amount=Decimal(1000000), created_by=user_id, contributions=[])
    session.add_all([vacation, cushion])
    await session.flush()
    await contribute(session, vacation, user_id, Decimal(120000))
    await contribute(session, cushion, user_id, Decimal(250000))
    now = datetime.now(UTC)
    session.add_all([
        WishlistItem(household_id=household_id, user_id=user_id, title="Беспроводные наушники",
                     price=Decimal(35000), cool_off_hours=24, created_at=now - timedelta(hours=3)),
        WishlistItem(household_id=household_id, user_id=user_id, title="Новые кроссовки",
                     price=Decimal(48000), cool_off_hours=72, created_at=now - timedelta(hours=80)),
        WishlistItem(household_id=household_id, user_id=user_id, title="Кофемашина", price=Decimal(90000),
                     cool_off_hours=168, created_at=now - timedelta(days=9), decision=WishDecision.refused,
                     decided_at=now - timedelta(days=2), goal_id=cushion.id),
    ])
    for title in ("молоко", "яйца", "гречка", "яблоки", "средство для посуды"):
        session.add(ShoppingListItem(household_id=household_id, title=title, added_by=user_id))
    await session.commit()


if __name__ == "__main__":
    asyncio.run(main())
