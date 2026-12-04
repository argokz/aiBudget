"""Что приготовить из купленного: Claude предлагает рецепты по продуктам семьи за последние дни."""

import json
import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.i18n import AI_LANGUAGE, norm_lang
from app.models import Household, Report
from app.services.ai import client as ai
from app.services.nutrition.diary import pantry
from app.services.tz import as_utc, country_tz

log = logging.getLogger(__name__)


class Recipe(BaseModel):
    title: str
    minutes: int = Field(description="Время приготовления, мин")
    servings: int
    kcal_per_serving: int
    protein_g: int = Field(description="Белки на порцию, г")
    fat_g: int
    carbs_g: int
    uses: list[str] = Field(description="Какие продукты из купленного используются")
    need_to_buy: list[str] = Field(description="Чего не хватает (не больше 3 позиций, можно пустой)")
    steps: list[str] = Field(description="3–8 коротких шагов")
    healthy_note: str = Field(description="Чем блюдо полезно или как сделать его полезнее, одно предложение")


class RecipesResult(BaseModel):
    recipes: list[Recipe]


SYSTEM = """Ты — домашний повар-нутрициолог в приложении семейного бюджета (Казахстан и Центральная Азия).
По списку недавно купленных продуктов предложи 3 разных блюда на каждый день на языке, указанном в запросе.

Правила:
- Максимально используй то, что уже куплено, — так семья экономит и не выбрасывает еду.
  Сначала то, что портится быстрее (мясо, рыба, молочное, зелень, овощи).
- Докупать — не больше 3 простых недорогих продуктов; соль, перец, масло и воду считаем имеющимися.
- Простые домашние рецепты, понятные шаги. Подходят и местные блюда, и обычная домашняя кухня.
- Блюда сбалансированные: белок + овощи/крупа, без лишнего жарения и сахара.
- Сладости и снеки из списка в основу блюда не бери.
- КБЖУ — реалистичная оценка на порцию."""


def recipes_for(report: Report, lang: str | None) -> list[dict] | None:
    """Рецепты на языке lang, если уже составлены; старые записи (до локализации) — русские."""
    versions = report.data.get("langs") or {"ru": report.data.get("recipes")}
    return versions.get(norm_lang(lang))


async def build_recipes(
    session: AsyncSession, household: Household, force: bool = False, now: datetime | None = None,
    lang: str | None = "ru",
) -> Report | None:
    """Рецепты на сегодня (кэш на день, отдельно на каждый язык). None — если еды за 2 недели не покупали."""
    lang = norm_lang(lang)
    tz = country_tz(household.country)
    today = (now or datetime.now(UTC)).astimezone(tz).date()
    existing = await session.scalar(
        select(Report).where(Report.household_id == household.id, Report.kind == "recipes", Report.period_start == today)
    )
    if existing and not force and recipes_for(existing, lang) is not None:
        return existing

    items = [p for p in await pantry(session, household.id, days=14) if (p.health_score or 3) >= 2]
    if not items:
        return None
    now_utc = datetime.now(UTC)
    products = [
        {"name": p.generic_name, "bought_days_ago": max((now_utc - as_utc(p.bought_at)).days, 0)}
        for p in items[:40]
    ]
    result = await ai.parse(
        RecipesResult,
        AI_LANGUAGE[lang] + "\n\nНедавно куплено (JSON):\n" + json.dumps(products, ensure_ascii=False),
        system=SYSTEM,
        effort="medium",
    )
    recipes = [r.model_dump() for r in result.recipes[:3]]
    versions = {} if force or existing is None else (existing.data.get("langs") or {"ru": existing.data["recipes"]})
    data = {"langs": {**versions, lang: recipes}, "pantry": [p["name"] for p in products]}
    if existing:
        existing.data = data
        report = existing
    else:
        report = Report(household_id=household.id, kind="recipes", period_start=today,
                        period_end=today + timedelta(days=1), data=data, ai=True)
        session.add(report)
    await session.commit()
    return report
