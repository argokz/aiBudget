"""Фиксированная таксономия категорий. ИИ выбирает только из этого списка (slug)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category

# slug, parent, ru, kk, en, is_food, impulse_prone
TAXONOMY: list[tuple[str, str | None, str, str, str, bool, bool]] = [
    ("food", None, "Продукты", "Азық-түлік", "Groceries", True, False),
    ("food.dairy", "food", "Молочные продукты и яйца", "Сүт өнімдері мен жұмыртқа", "Dairy & eggs", True, False),
    ("food.meat", "food", "Мясо и птица", "Ет және құс", "Meat & poultry", True, False),
    ("food.fish", "food", "Рыба и морепродукты", "Балық және теңіз өнімдері", "Fish & seafood", True, False),
    ("food.vegetables", "food", "Овощи и зелень", "Көкөністер", "Vegetables", True, False),
    ("food.fruits", "food", "Фрукты и ягоды", "Жемістер", "Fruits & berries", True, False),
    ("food.bakery", "food", "Хлеб и выпечка", "Нан және тоқаш", "Bread & bakery", True, False),
    ("food.grains", "food", "Крупы, макароны, мука", "Жарма, макарон, ұн", "Grains & pasta", True, False),
    ("food.canned", "food", "Консервы и соусы", "Консервілер мен тұздықтар", "Canned food & sauces", True, False),
    ("food.oil_spices", "food", "Масло, специи, приправы", "Май, дәмдеуіштер", "Oil & spices", True, False),
    ("food.frozen", "food", "Замороженные продукты", "Мұздатылған өнімдер", "Frozen food", True, False),
    ("food.ready", "food", "Готовая еда и кулинария", "Дайын тағам", "Ready meals", True, True),
    ("food.sweets", "food", "Сладости и десерты", "Тәттілер", "Sweets & desserts", True, True),
    ("food.snacks", "food", "Снеки и чипсы", "Снектер", "Snacks & chips", True, True),
    ("food.drinks", "food", "Напитки (безалкогольные)", "Сусындар", "Soft drinks", True, True),
    ("food.tea_coffee", "food", "Чай и кофе", "Шай және кофе", "Tea & coffee", True, False),
    ("food.baby", "food", "Детское питание", "Балалар тағамы", "Baby food", True, False),
    ("alcohol", None, "Алкоголь", "Алкоголь", "Alcohol", True, True),
    ("tobacco", None, "Табак", "Темекі", "Tobacco", False, True),
    ("cafe", None, "Кафе, рестораны, доставка", "Кафе, мейрамхана", "Cafes & delivery", True, True),
    ("household", None, "Бытовая химия и хозтовары", "Тұрмыстық химия", "Household supplies", False, False),
    ("hygiene", None, "Гигиена и косметика", "Гигиена және косметика", "Personal care", False, False),
    ("pharmacy", None, "Аптека и здоровье", "Дәріхана", "Pharmacy & health", False, False),
    ("kids", None, "Детские товары", "Балалар тауарлары", "Kids", False, False),
    ("pets", None, "Товары для животных", "Жануарларға арналған", "Pets", False, False),
    ("clothes", None, "Одежда и обувь", "Киім және аяқ киім", "Clothes & shoes", False, True),
    ("electronics", None, "Электроника и техника", "Электроника", "Electronics", False, True),
    ("home", None, "Дом и ремонт", "Үй және жөндеу", "Home & repair", False, False),
    ("transport", None, "Транспорт и топливо", "Көлік және жанармай", "Transport & fuel", False, False),
    ("utilities", None, "Связь и коммунальные", "Байланыс және коммуналдық", "Utilities & telecom", False, False),
    ("entertainment", None, "Развлечения и хобби", "Ойын-сауық", "Entertainment", False, True),
    ("education", None, "Образование и книги", "Білім және кітаптар", "Education & books", False, False),
    ("gifts", None, "Подарки", "Сыйлықтар", "Gifts", False, True),
    ("other", None, "Прочее", "Басқа", "Other", False, False),
]

CATEGORY_SLUGS = [t[0] for t in TAXONOMY]


async def seed_categories(session: AsyncSession) -> None:
    existing = {c.slug: c for c in (await session.scalars(select(Category))).all()}
    for slug, parent, ru, kk, en, is_food, impulse in TAXONOMY:
        cat = existing.get(slug)
        if cat is None:
            cat = Category(slug=slug)
            session.add(cat)
            existing[slug] = cat
        cat.name_ru, cat.name_kk, cat.name_en = ru, kk, en
        cat.is_food, cat.impulse_prone = is_food, impulse
    await session.flush()
    for slug, parent, *_ in TAXONOMY:
        existing[slug].parent_id = existing[parent].id if parent else None
    await session.commit()


async def categories_by_slug(session: AsyncSession) -> dict[str, Category]:
    return {c.slug: c for c in (await session.scalars(select(Category))).all()}


def taxonomy_prompt() -> str:
    """Список категорий для системного промпта (стабильный → хорошо кэшируется)."""
    return "\n".join(f"- {slug}: {ru} / {en}" for slug, _, ru, _, en, _, _ in TAXONOMY)
