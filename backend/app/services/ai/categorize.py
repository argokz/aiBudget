"""Нормализация позиций чека в канонические товары + категория + КБЖУ.

Сначала смотрим кэш `product_aliases` (строка чека + сеть → товар); неизвестные позиции
одним батчем отправляем в Claude.
"""

import json
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Category, Product, ProductAlias
from app.schemas.extraction import ClassificationResult, ItemClassification
from app.services.ai import client as ai
from app.services.categories import CATEGORY_SLUGS, categories_by_slug, taxonomy_prompt

BATCH = 60

SYSTEM = f"""Ты классифицируешь позиции кассовых чеков (Казахстан, Узбекистан, Россия и др.)
для приложения семейного бюджета и питания.

Для каждой позиции:
- product_name: понятное название товара по-русски с ключевыми характеристиками
  (жирность, объём/вес, сорт), без кассовых кодов и сокращений. Бренд — в поле brand.
- generic_name: общее название в единственном числе, строчными, по-русски («молоко», «хлеб белый»,
  «куриное филе») — по нему сравниваются цены одинаковых товаров в разных магазинах.
- category: slug строго из списка ниже.
- КБЖУ на 100 г/мл — типичные значения для такого продукта; для не-еды — null.
- health_score и unhealthy_reasons — только для еды и напитков; для остального null и [].
- Если позиция непонятна — category "other", не выдумывай характеристики.

Категории:
{taxonomy_prompt()}"""


def normalize_raw_name(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip().lower()[:255]


def chain_key(chain: str | None) -> str:
    return normalize_raw_name(chain or "")[:120]


async def _ask_claude(names: list[str], country: str | None) -> list[ItemClassification]:
    s = get_settings()
    results: list[ItemClassification] = []
    for start in range(0, len(names), BATCH):
        chunk = names[start : start + BATCH]
        payload = json.dumps([{"index": i, "name": n} for i, n in enumerate(chunk)], ensure_ascii=False)
        text = f"Страна чека: {country or 'неизвестно'}.\nПозиции:\n{payload}"
        res = await ai.parse(
            ClassificationResult, text, system=SYSTEM, model=s.claude_categorize_model, effort="low"
        )
        for item in res.items:
            if 0 <= item.index < len(chunk):
                item.index += start
                results.append(item)
    return results


async def _find_or_create_product(
    session: AsyncSession, c: ItemClassification, cats: dict[str, Category]
) -> Product:
    existing = await session.scalar(
        select(Product).where(func.lower(Product.name) == c.product_name.lower()).limit(1)
    )
    if existing:
        return existing
    category = cats.get(c.category if c.category in CATEGORY_SLUGS else "other")
    product = Product(
        name=c.product_name[:255],
        generic_name=c.generic_name.lower()[:120],
        brand=c.brand,
        category_id=category.id if category else None,
        is_food=c.is_food,
        net_weight_g=c.net_weight_g,
        kcal_100g=c.kcal_100g,
        protein_100g=c.protein_100g,
        fat_100g=c.fat_100g,
        carbs_100g=c.carbs_100g,
        sugar_100g=c.sugar_100g,
        health_score=c.health_score,
        unhealthy_reasons=c.unhealthy_reasons or [],
        nutrition_source="ai" if c.kcal_100g is not None else None,
    )
    session.add(product)
    await session.flush()
    return product


async def classify_items(
    session: AsyncSession, raw_names: list[str], chain: str | None, country: str | None
) -> list[Product | None]:
    """Товар для каждой позиции (в том же порядке). None — если классифицировать не удалось."""
    key = chain_key(chain)
    norms = [normalize_raw_name(n) for n in raw_names]
    aliases = (
        await session.scalars(
            select(ProductAlias).where(ProductAlias.raw_name_norm.in_(set(norms)), ProductAlias.chain_key == key)
        )
    ).all()
    by_norm = {a.raw_name_norm: a.product_id for a in aliases}

    unknown = sorted({n for n in norms if n not in by_norm})
    if unknown:
        cats = await categories_by_slug(session)
        originals = {normalize_raw_name(n): n for n in raw_names}
        for c in await _ask_claude([originals[n] for n in unknown], country):
            norm = unknown[c.index]
            if norm in by_norm:
                continue
            product = await _find_or_create_product(session, c, cats)
            session.add(ProductAlias(raw_name_norm=norm, chain_key=key, product_id=product.id))
            by_norm[norm] = product.id
        await session.flush()

    ids = {pid for pid in by_norm.values()}
    products = {p.id: p for p in (await session.scalars(select(Product).where(Product.id.in_(ids)))).all()}
    return [products.get(by_norm.get(n)) for n in norms]
