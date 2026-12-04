"""Здоровье и питание. Профиль, вес и дневник — личные (/me/...), продукты и рецепты — семейные."""

from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select

from app.api.deps import CurrentUser, Editor, Lang, Member, SessionDep
from app.models import FoodEntry, FoodSource, HealthProfile, Household, Product, Report, WeightEntry
from app.schemas.health import (
    DayOut,
    EstimateOut,
    FoodEntryOut,
    FoodFromProductIn,
    FoodIn,
    FoodTextIn,
    PantryItemOut,
    ProfileIn,
    ProfileOut,
    RecipesOut,
    TargetsOut,
    WeightIn,
    WeightOut,
)
from app.services.ai.client import AIError, AINotConfigured
from app.services.nutrition import diary
from app.services.nutrition.recipes import build_recipes, recipes_for
from app.services.nutrition.targets import compute_targets
from app.services.tz import country_tz

router = APIRouter(tags=["health"])
MAX_PHOTO = 10 * 1024 * 1024


async def _targets(session, user) -> TargetsOut:
    profile = await session.get(HealthProfile, user.id)
    weight = await diary.latest_weight(session, user.id)
    return TargetsOut(**asdict(compute_targets(profile, weight, await diary.local_today(session, user))))


async def _set_weight(session, user_id: int, day: date, weight: float) -> None:
    entry = await session.scalar(select(WeightEntry).where(WeightEntry.user_id == user_id, WeightEntry.day == day))
    if entry:
        entry.weight_kg = weight
    else:
        session.add(WeightEntry(user_id=user_id, day=day, weight_kg=weight))


@router.get("/me/health/profile", response_model=ProfileOut)
async def get_profile(user: CurrentUser, session: SessionDep):
    profile = await session.get(HealthProfile, user.id) or HealthProfile(user_id=user.id)
    defaults = ProfileIn()
    return ProfileOut(
        sex=profile.sex, birth_year=profile.birth_year, height_cm=profile.height_cm,
        activity=profile.activity or defaults.activity, goal=profile.goal or defaults.goal,
        target_weight_kg=profile.target_weight_kg, pace_kg_week=profile.pace_kg_week or defaults.pace_kg_week,
        tips_enabled=profile.tips_enabled if profile.tips_enabled is not None else True,
        weight_kg=await diary.latest_weight(session, user.id), targets=await _targets(session, user),
    )


@router.put("/me/health/profile", response_model=ProfileOut)
async def put_profile(body: ProfileIn, user: CurrentUser, session: SessionDep):
    profile = await session.get(HealthProfile, user.id)
    if profile is None:
        profile = HealthProfile(user_id=user.id)
        session.add(profile)
    for field in ("sex", "birth_year", "height_cm", "activity", "goal", "target_weight_kg", "pace_kg_week",
                  "tips_enabled"):
        setattr(profile, field, getattr(body, field))
    if body.weight_kg:
        await _set_weight(session, user.id, await diary.local_today(session, user), body.weight_kg)
    await session.commit()
    return await get_profile(user, session)


@router.post("/me/health/weight", response_model=list[WeightOut])
async def add_weight(body: WeightIn, user: CurrentUser, session: SessionDep):
    await _set_weight(session, user.id, body.day or await diary.local_today(session, user), body.weight_kg)
    await session.commit()
    return await weight_history(user, session)


@router.get("/me/health/weight", response_model=list[WeightOut])
async def weight_history(user: CurrentUser, session: SessionDep, days: int = 180):
    since = await diary.local_today(session, user) - timedelta(days=min(days, 3650))
    rows = (
        await session.scalars(
            select(WeightEntry).where(WeightEntry.user_id == user.id, WeightEntry.day >= since).order_by(WeightEntry.day)
        )
    ).all()
    return [WeightOut(day=w.day, weight_kg=w.weight_kg) for w in rows]


# ---------------- Дневник ----------------


def _entry_out(e: FoodEntry) -> FoodEntryOut:
    return FoodEntryOut.model_validate(e, from_attributes=True)


@router.get("/me/health/diary", response_model=DayOut)
async def get_day(user: CurrentUser, session: SessionDep, day: date | None = None):
    day = day or await diary.local_today(session, user)
    entries = await diary.day_entries(session, user.id, day)
    t = diary.totals(entries)
    return DayOut(day=day, entries=[_entry_out(e) for e in entries], kcal=t.kcal, protein_g=t.protein_g,
                  fat_g=t.fat_g, carbs_g=t.carbs_g, by_meal=t.by_meal, targets=await _targets(session, user))


async def _meal_and_day(session, user, meal, day):
    household = await diary.user_household(session, user)
    local_now = datetime.now(UTC).astimezone(country_tz(household.country if household else None))
    return meal or diary.guess_meal(local_now), day or local_now.date()


@router.post("/me/health/diary", response_model=DayOut, status_code=201)
async def add_food(body: FoodIn, user: CurrentUser, session: SessionDep):
    """Запись вручную или подтверждённая оценка ИИ (клиент может поправить цифры перед сохранением)."""
    if body.source == FoodSource.product:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Для купленного используйте /me/health/diary/product")
    meal, day = await _meal_and_day(session, user, body.meal, body.day)
    session.add(FoodEntry(user_id=user.id, day=day, meal=meal, **body.model_dump(exclude={"meal", "day"})))
    await session.commit()
    return await get_day(user, session, day)


@router.post("/me/health/diary/product", response_model=DayOut, status_code=201)
async def add_food_from_product(body: FoodFromProductIn, user: CurrentUser, session: SessionDep):
    product = await session.get(Product, body.product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Товар не найден")
    try:
        values = diary.entry_from_product(product, body.grams)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    meal, day = await _meal_and_day(session, user, body.meal, body.day)
    session.add(FoodEntry(user_id=user.id, day=day, meal=meal, **values))
    await session.commit()
    return await get_day(user, session, day)


@router.delete("/me/health/diary/{entry_id}", status_code=204)
async def delete_food(entry_id: int, user: CurrentUser, session: SessionDep):
    entry = await session.get(FoodEntry, entry_id)
    if entry is None or entry.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Запись не найдена")
    await session.delete(entry)
    await session.commit()


def _ai_error(e: AIError) -> HTTPException:
    if isinstance(e, AINotConfigured):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ИИ не настроен на сервере")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Не удалось оценить: {e}")


@router.post("/me/health/estimate", response_model=EstimateOut)
async def estimate_text(body: FoodTextIn, user: CurrentUser, lang: Lang):
    """Оценка КБЖУ по описанию («тарелка плова и чай с сахаром»). Не сохраняет — клиент подтверждает."""
    try:
        return EstimateOut(**(await diary.estimate_text(body.text, lang)).model_dump())
    except AIError as e:
        raise _ai_error(e) from e


@router.post("/me/health/estimate-photo", response_model=EstimateOut)
async def estimate_photo(
    user: CurrentUser,
    lang: Lang,
    file: Annotated[UploadFile, File(description="Фото блюда")],
    comment: Annotated[str | None, Form(max_length=300)] = None,
):
    data = await file.read()
    if len(data) > MAX_PHOTO:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Фото слишком большое (максимум 10 МБ)")
    try:
        return EstimateOut(**(await diary.estimate_photo(data, comment, lang)).model_dump())
    except AIError as e:
        raise _ai_error(e) from e


# ---------------- Купленное и рецепты (семейное) ----------------


@router.get("/households/{household_id}/pantry", response_model=list[PantryItemOut])
async def get_pantry(household_id: int, member: Member, session: SessionDep, days: int = 14):
    return [PantryItemOut(**asdict(p)) for p in await diary.pantry(session, household_id, min(days, 60))]


@router.get("/households/{household_id}/recipes", response_model=RecipesOut)
async def get_recipes(household_id: int, member: Member, session: SessionDep, lang: Lang):
    """Рецепты на сегодня, если уже составлены (без вызова ИИ)."""
    household = await session.get(Household, household_id)
    report = await session.scalar(
        select(Report).where(Report.household_id == household_id, Report.kind == "recipes")
        .order_by(Report.period_start.desc()).limit(1)
    )
    today = datetime.now(UTC).astimezone(country_tz(household.country)).date()
    recipes = recipes_for(report, lang) if report is not None and report.period_start == today else None
    if recipes is None:  # на этом языке ещё не составляли — клиент предложит кнопку «Подобрать»
        pantry_size = len(await diary.pantry(session, household.id))
        return RecipesOut(day=None, recipes=[], pantry_size=pantry_size)
    return RecipesOut(day=report.period_start, recipes=recipes, pantry_size=len(report.data["pantry"]))


@router.post("/households/{household_id}/recipes", response_model=RecipesOut)
async def make_recipes(
    household_id: int, member: Editor, session: SessionDep, lang: Lang, regenerate: bool = False
):
    household = await session.get(Household, household_id)
    try:
        report = await build_recipes(session, household, force=regenerate, lang=lang)
    except AIError as e:
        raise _ai_error(e) from e
    if report is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "За последние 2 недели нет чеков с едой — не из чего готовить")
    return RecipesOut(day=report.period_start, recipes=recipes_for(report, lang), pantry_size=len(report.data["pantry"]))
