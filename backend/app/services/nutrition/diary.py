"""Дневник питания: запись из купленного (КБЖУ товара) или оценка Claude по описанию / фото блюда."""

import base64
import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FoodEntry, FoodSource, Household, Meal, Product, Receipt, ReceiptItem, User, WeightEntry
from app.i18n import AI_LANGUAGE, norm_lang
from app.services.ai import client as ai
from app.services.analytics import COUNTED
from app.services.tz import country_tz


class EstimatedFood(BaseModel):
    title: str = Field(description="Название блюда или продукта на языке, указанном в запросе")
    grams: float = Field(description="Вес порции в граммах (или мл для напитков)")
    kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float


class FoodEstimate(BaseModel):
    is_food: bool = Field(description="false, если в описании/на фото нет еды")
    items: list[EstimatedFood]
    confidence: Literal["low", "medium", "high"]
    note: str | None = Field(description="Короткое пояснение допущений (размер порции и т.п.), если важно")


ESTIMATE_SYSTEM = """Ты оцениваешь калорийность и БЖУ еды для дневника питания.
Пользователи в основном из Казахстана и Центральной Азии: учитывай местные блюда (плов, бешбармак, лагман,
манты, баурсаки, самса, куырдак, шорпа, казы, айран, кумыс, курт) и обычные домашние блюда.

Правила:
- Если порция не указана — бери типичную домашнюю порцию и скажи об этом в note.
- Значения — на всю порцию, а не на 100 г.
- Несколько блюд — отдельными items. Напитки с калориями (сладкий чай, кофе с молоком, сок) — тоже items.
- Не выдумывай точность: при неуверенности confidence="low"."""


def user_tz(household: Household | None):
    return country_tz(household.country if household else "KZ")


async def user_household(session: AsyncSession, user: User) -> Household | None:
    from app.services.accounts import list_user_households

    if user.active_household_id:
        h = await session.get(Household, user.active_household_id)
        if h:
            return h
    rows = await list_user_households(session, user.id)
    return rows[0][0] if rows else None


async def local_today(session: AsyncSession, user: User) -> date:
    return datetime.now(UTC).astimezone(user_tz(await user_household(session, user))).date()


async def estimate_text(text: str, lang: str | None = "ru") -> FoodEstimate:
    return await ai.parse(FoodEstimate, f"{AI_LANGUAGE[norm_lang(lang)]}\n\nЧто съедено: {text}",
                          system=ESTIMATE_SYSTEM, effort="low")


async def estimate_photo(image_bytes: bytes, comment: str | None = None, lang: str | None = "ru") -> FoodEstimate:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.standard_b64encode(buf.getvalue()).decode()}},
        {"type": "text", "text": AI_LANGUAGE[norm_lang(lang)] + "\n\nОцени еду на фото."
         + (f" Комментарий: {comment}" if comment else "")},
    ]
    return await ai.parse(FoodEstimate, content, system=ESTIMATE_SYSTEM, effort="low")


def entry_from_product(product: Product, grams: float) -> dict:
    if not product.is_food or product.kcal_100g is None:
        raise ValueError("Для этого товара нет данных о калорийности")
    k = grams / 100
    return {
        "title": product.name,
        "grams": grams,
        "kcal": round(product.kcal_100g * k, 1),
        "protein_g": round((product.protein_100g or 0) * k, 1),
        "fat_g": round((product.fat_100g or 0) * k, 1),
        "carbs_g": round((product.carbs_100g or 0) * k, 1),
        "source": FoodSource.product,
        "product_id": product.id,
    }


@dataclass
class DayTotals:
    kcal: float = 0
    protein_g: float = 0
    fat_g: float = 0
    carbs_g: float = 0
    by_meal: dict[str, float] = field(default_factory=dict)


async def day_entries(session: AsyncSession, user_id: int, day: date) -> list[FoodEntry]:
    return list(
        (
            await session.scalars(
                select(FoodEntry).where(FoodEntry.user_id == user_id, FoodEntry.day == day).order_by(FoodEntry.id)
            )
        ).all()
    )


def totals(entries: list[FoodEntry]) -> DayTotals:
    t = DayTotals()
    for e in entries:
        t.kcal += e.kcal
        t.protein_g += e.protein_g
        t.fat_g += e.fat_g
        t.carbs_g += e.carbs_g
        t.by_meal[e.meal.value] = t.by_meal.get(e.meal.value, 0) + e.kcal
    t.kcal, t.protein_g, t.fat_g, t.carbs_g = (round(x, 1) for x in (t.kcal, t.protein_g, t.fat_g, t.carbs_g))
    return t


def guess_meal(local_now: datetime) -> Meal:
    h = local_now.hour
    if 5 <= h < 11:
        return Meal.breakfast
    if 11 <= h < 16:
        return Meal.lunch
    if 17 <= h < 22:
        return Meal.dinner
    return Meal.snack


async def latest_weight(session: AsyncSession, user_id: int) -> float | None:
    return await session.scalar(
        select(WeightEntry.weight_kg).where(WeightEntry.user_id == user_id).order_by(WeightEntry.day.desc()).limit(1)
    )


@dataclass
class PantryItem:
    product_id: int
    name: str
    generic_name: str
    bought_at: datetime
    quantity: float
    unit: str
    kcal_100g: float | None
    net_weight_g: float | None
    health_score: int | None


async def pantry(session: AsyncSession, household_id: int, days: int = 14) -> list[PantryItem]:
    """Еда, купленная семьёй за последние дни (по товарам, свежие сверху)."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await session.execute(
            select(Product, func.max(Receipt.purchased_at), func.sum(ReceiptItem.quantity), func.max(ReceiptItem.unit))
            .join(ReceiptItem, ReceiptItem.product_id == Product.id)
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(
                Receipt.household_id == household_id,
                Receipt.status.in_(COUNTED),
                Receipt.purchased_at >= since,
                Product.is_food.is_(True),
            )
            .group_by(Product.id)
            .order_by(func.max(Receipt.purchased_at).desc())
        )
    ).all()
    return [
        PantryItem(p.id, p.name, p.generic_name, bought, float(qty), unit, p.kcal_100g, p.net_weight_g, p.health_score)
        for p, bought, qty, unit in rows
    ]
