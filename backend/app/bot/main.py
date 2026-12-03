"""Telegram-бот: `python -m app.bot.main`.

Фото чека / QR-ссылка / геолокация → чек в обработку; результат приходит сообщением.
"""

import asyncio
import io
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    FoodEntry,
    FoodSource,
    HealthProfile,
    Household,
    Receipt,
    Role,
    SavingsGoal,
    ShoppingListItem,
    User,
    WeightEntry,
)
from app.services import analytics
from app.services.ai.client import AIError
from app.services.budgets import Month, budget_statuses, month_leftover, transfer_leftover
from app.services.goals import GoalError, goal_status
from app.services.reports import build_weekly_report, report_text
from app.services.shopping import open_items
from app.services.nutrition import diary
from app.services.nutrition.recipes import build_recipes
from app.services.nutrition.targets import compute_targets
from app.services.tz import country_tz
from app.services.accounts import (
    InviteError,
    accept_invite,
    active_household,
    create_invite,
    get_membership,
    get_or_create_tg_user,
    list_user_households,
    role_at_least,
    telegram_invite_link,
)
from app.services.receipts.create import ReceiptInputError, create_receipt
from app.services.receipts.qr.registry import is_fiscal_qr
from app.services.receipts.queue import enqueue_receipt
from app.services.receipts.summary import money

log = logging.getLogger(__name__)
router = Router()

LOCATION_TTL = 30 * 60
_last_location: dict[int, tuple[float, float, float]] = {}  # tg_id → (lat, lon, ts)

MAIN_KB = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="💰 Лимиты")],
        [KeyboardButton(text="🎯 Копилки"), KeyboardButton(text="🛒 Список")],
        [KeyboardButton(text="👨‍👩‍👧 Семья")],
        [KeyboardButton(text="📍 Я в магазине", request_location=True)],
    ],
    resize_keyboard=True,
)

HELP = (
    "Я веду семейный бюджет по чекам.\n\n"
    "📸 Пришлите фото чека (лучше целиком, с QR-кодом) — я распознаю покупки, "
    "категории, калорийность и магазин.\n"
    "🔗 Можно прислать ссылку из QR-кода чека.\n"
    "📍 Отправьте геолокацию перед фото — так я точнее определю магазин.\n\n"
    "/stats — расходы за месяц\n/budget — лимиты\n/goals — копилки\n"
    "/list — список покупок, /add молоко, хлеб — добавить\n/report — отчёт за неделю\n"
    "/leftover — остаток лимита в копилку\n\n"
    "🍽 Питание: /eat плов и чай — записать съеденное (или фото блюда с подписью «еда»), "
    "/today — итог дня, /weight 72.5 — вес, /recipes — что приготовить из купленного, /tips off — без советов\n"
    "/family — семья и приглашения\n/invite — пригласить члена семьи"
)


async def _user(session, message_from) -> User:
    user, _ = await get_or_create_tg_user(
        session, message_from.id, message_from.full_name, message_from.language_code
    )
    return user


def _recent_location(tg_id: int) -> tuple[float | None, float | None]:
    loc = _last_location.get(tg_id)
    if loc and time.time() - loc[2] < LOCATION_TTL:
        return loc[0], loc[1]
    return None, None


@router.message(CommandStart())
async def start(message: Message, command: CommandObject):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        text = HELP
        if command.args and command.args.startswith("join_"):
            try:
                household = await accept_invite(session, command.args.removeprefix("join_"), user)
                text = f"✅ Вы присоединились к «{household.name}». Чеки теперь попадают в общий бюджет.\n\n" + HELP
            except InviteError as e:
                text = f"⚠️ {e}\n\n" + HELP
        else:
            await active_household(session, user)
        await session.commit()
    await message.answer(text, reply_markup=MAIN_KB)


@router.message(Command("help"))
async def help_(message: Message):
    await message.answer(HELP, reply_markup=MAIN_KB)


@router.message(F.location)
async def location(message: Message):
    _last_location[message.from_user.id] = (message.location.latitude, message.location.longitude, time.time())
    await message.answer("📍 Запомнил, где вы. Пришлите фото чека в течение 30 минут.")


async def _submit(message: Message, image: bytes | None = None, ext: str = "jpg", qr_text: str | None = None):
    lat, lon = _recent_location(message.from_user.id)
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, role = await active_household(session, user)
        if not role_at_least(role, Role.member):
            await message.answer("У вашей роли нет прав добавлять чеки в это хозяйство.")
            return
        await session.commit()
        try:
            receipt = await create_receipt(
                session, household.id, user.id, image=image, image_ext=ext, qr_text=qr_text, lat=lat, lon=lon
            )
        except ReceiptInputError as e:
            await message.answer(f"⚠️ {e}")
            return
    await message.answer(f"⏳ Чек №{receipt.id} принят, распознаю… ({household.name})")
    await enqueue_receipt(receipt.id, notify=True)


FOOD_CAPTIONS = ("еда", "/eat", "eat", "тамақ")


@router.message(F.photo)
async def photo(message: Message, bot: Bot):
    buf = io.BytesIO()
    await bot.download(message.photo[-1], destination=buf)
    caption = (message.caption or "").strip()
    if caption.lower().startswith(FOOD_CAPTIONS):
        await message.answer("⏳ Смотрю, что на тарелке…")
        comment = caption.split(maxsplit=1)[1] if " " in caption else None
        try:
            estimate = await diary.estimate_photo(buf.getvalue(), comment)
        except AIError as e:
            await message.answer(f"Не получилось оценить: {e}")
            return
        await _save_estimate(message, estimate)
        return
    await _submit(message, image=buf.getvalue())


@router.message(F.document & F.document.mime_type.startswith("image/"))
async def image_document(message: Message, bot: Bot):
    buf = io.BytesIO()
    await bot.download(message.document, destination=buf)
    ext = (message.document.file_name or "photo.jpg").rsplit(".", 1)[-1]
    await _submit(message, image=buf.getvalue(), ext=ext)


@router.message(Command("stats"))
@router.message(F.text == "📊 Статистика")
async def stats(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        now = datetime.now(UTC)
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        s = await analytics.summary(session, household.id, start, now)
    cur = household.currency
    if not s.receipts:
        await message.answer("В этом месяце чеков пока нет. Пришлите фото чека 📸")
        return
    lines = [
        f"📊 {household.name}, {start:%m.%Y}",
        f"Потрачено: {money(s.total, cur)} · чеков: {s.receipts} · средний чек: {money(s.avg_receipt, cur)}",
        "",
    ]
    lines += [f"• {a.name}: {money(a.amount, cur)} ({a.share:.0%})" for a in s.by_category[:8]]
    if len(s.by_member) > 1:
        lines += ["", "По членам семьи:"] + [f"• {a.name}: {money(a.amount, cur)}" for a in s.by_member]
    if s.impulse_total:
        lines += ["", f"⚡ Спонтанные покупки: {money(s.impulse_total, cur)}"]
    n = s.nutrition
    if n.kcal:
        lines += ["", f"🍽 Куплено еды: ~{n.kcal:,.0f} ккал · Б {n.protein_g:.0f} · Ж {n.fat_g:.0f} · У {n.carbs_g:.0f} г".replace(",", " ")]
        if n.unhealthy_amount:
            lines.append(f"🍩 На вредную еду: {money(n.unhealthy_amount, cur)}")
    await message.answer("\n".join(lines))


@router.message(Command("budget"))
@router.message(F.text == "💰 Лимиты")
async def budget(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        statuses = await budget_statuses(session, household)
    if not statuses:
        await message.answer("Лимиты не заданы. Настройте их в приложении: «Деньги» → «Лимиты».")
        return
    cur = household.currency
    icon = {"ok": "🟢", "warning": "🟡", "over": "🔴"}
    lines = [f"💰 Лимиты на месяц — {household.name}"]
    for st in statuses:
        line = f"{icon[st.level]} {st.category_name}: {money(st.spent, cur)} из {money(st.limit, cur)} ({st.percent:.0f}%)"
        if st.daily_allowance is not None and st.level != "over":
            line += f" · ~{money(st.daily_allowance, cur)}/день"
        if st.forecast_over and st.level != "over":
            line += f"\n   ⚠️ при таком темпе выйдет {money(st.forecast, cur)}"
        lines.append(line)
    await message.answer("\n".join(lines))


@router.message(Command("goals"))
@router.message(F.text == "🎯 Копилки")
async def goals(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        items = (
            await session.scalars(
                select(SavingsGoal).where(SavingsGoal.household_id == household.id, SavingsGoal.archived.is_(False))
            )
        ).all()
        cur = household.currency
        lines = [f"🎯 Копилки — {household.name}"]
        for g in items:
            st = goal_status(g)
            line = f"{g.emoji} {g.name}: {money(st.saved, cur)} из {money(g.target_amount, cur)} ({st.percent:.0f}%)"
            if st.monthly_needed:
                line += f"\n   откладывать по {money(st.monthly_needed, cur)}/мес до {g.deadline:%d.%m.%Y}"
            lines.append(line)
    if len(lines) == 1:
        lines.append("Пока нет ни одной. Создайте копилку в приложении: «Деньги» → «Копилки».")
    await message.answer("\n".join(lines))


@router.message(Command("list"))
@router.message(F.text == "🛒 Список")
async def shopping(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        items = await open_items(session, household.id)
    if not items:
        await message.answer(
            "🛒 Список покупок пуст.\nДобавьте: /add молоко, хлеб, яйца\n"
            "Когда пришлёте чек, купленное вычеркнется само, а всё, чего не было в списке, "
            "попадёт в «незапланированное»."
        )
        return
    buttons = [[InlineKeyboardButton(text=f"✔ {i.title}", callback_data=f"sl:{i.id}")] for i in items[:30]]
    await message.answer(
        f"🛒 Список покупок — {household.name} ({len(items)}):\nНажмите, чтобы вычеркнуть. Добавить: /add …",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.message(Command("add"))
async def shopping_add(message: Message, command: CommandObject):
    titles = [t.strip()[:120] for t in (command.args or "").replace("\n", ",").split(",") if t.strip()]
    if not titles:
        await message.answer("Напишите, что купить: /add молоко, хлеб, яйца")
        return
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        for t in titles:
            session.add(ShoppingListItem(household_id=household.id, title=t, added_by=user.id))
        await session.commit()
    await message.answer(f"🛒 Добавлено: {', '.join(titles)}")


@router.callback_query(F.data.startswith("sl:"))
async def shopping_check(cb: CallbackQuery):
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        item = await session.get(ShoppingListItem, int(cb.data.split(":")[1]))
        if item is None or await get_membership(session, item.household_id, user.id) is None:
            await cb.answer("Не найдено", show_alert=True)
            return
        item.checked_at = datetime.now(UTC)
        title = item.title
        await session.commit()
    await cb.answer(f"Вычеркнуто: {title}")


@router.message(Command("report"))
async def weekly(message: Message):
    await message.answer("⏳ Готовлю отчёт за прошлую неделю…")
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        report = await build_weekly_report(session, household)
        text = report_text(report, household.currency)
    await message.answer(text)


@router.message(Command("leftover"))
async def leftover(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, role = await active_household(session, user)
        await session.commit()
        tz = country_tz(household.country)
        prev = Month.of(datetime.now(UTC).astimezone(tz).replace(day=1) - timedelta(days=1), tz)
        left = await month_leftover(session, household, prev)
        goals_ = (
            await session.scalars(
                select(SavingsGoal).where(SavingsGoal.household_id == household.id, SavingsGoal.archived.is_(False))
            )
        ).all()
    cur = household.currency
    if left.transferred is not None:
        await message.answer(f"Остаток за {prev.key} уже в копилке: {money(left.transferred, cur)} 👍")
        return
    if left.amount <= 0:
        await message.answer(f"За {prev.key} остатка по лимитам нет. В этом месяце получится! 💪")
        return
    if not goals_ or not role_at_least(role, Role.member):
        await message.answer(f"Остаток за {prev.key}: {money(left.amount, cur)}. Создайте копилку в приложении.")
        return
    buttons = [[InlineKeyboardButton(text=f"{g.emoji} {g.name}", callback_data=f"lo:{prev.key}:{g.id}")] for g in goals_]
    await message.answer(
        f"🎉 За {prev.key} осталось {money(left.amount, cur)} от лимитов. В какую копилку отправить?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.callback_query(F.data.startswith("lo:"))
async def leftover_cb(cb: CallbackQuery):
    _, month_key, goal_id = cb.data.split(":")
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        goal = await session.get(SavingsGoal, int(goal_id))
        member = await get_membership(session, goal.household_id, user.id) if goal else None
        if member is None or not role_at_least(member.role, Role.member):
            await cb.answer("Нет доступа", show_alert=True)
            return
        household = await session.get(Household, goal.household_id)
        try:
            left = await transfer_leftover(session, household, Month.parse(month_key), goal, user.id)
        except GoalError as e:
            await cb.answer(str(e), show_alert=True)
            return
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(f"✅ {money(left.transferred, household.currency)} → {goal.emoji} {goal.name}")
    await cb.answer()


MEAL_TITLE = {"breakfast": "Завтрак", "lunch": "Обед", "dinner": "Ужин", "snack": "Перекус"}


async def _save_estimate(message: Message, estimate) -> None:
    if not estimate.is_food or not estimate.items:
        await message.answer("Не вижу еды 🤔 Опишите, что съели: /eat тарелка плова и чай с сахаром")
        return
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household = await diary.user_household(session, user)
        local_now = datetime.now(UTC).astimezone(country_tz(household.country if household else None))
        meal = diary.guess_meal(local_now)
        ids = []
        for it in estimate.items:
            entry = FoodEntry(user_id=user.id, day=local_now.date(), meal=meal, title=it.title[:255], grams=it.grams,
                              kcal=it.kcal, protein_g=it.protein_g, fat_g=it.fat_g, carbs_g=it.carbs_g,
                              source=FoodSource.ai)
            session.add(entry)
            await session.flush()
            ids.append(entry.id)
        await session.commit()
        day_total = diary.totals(await diary.day_entries(session, user.id, local_now.date()))
        targets = compute_targets(await session.get(HealthProfile, user.id), await diary.latest_weight(session, user.id),
                                  local_now.date())
    lines = [f"🍽 {MEAL_TITLE[meal.value]}:"]
    lines += [f"• {it.title} (~{it.grams:.0f} г) — {it.kcal:.0f} ккал" for it in estimate.items]
    if estimate.note:
        lines.append(f"ℹ️ {estimate.note}")
    lines.append("")
    lines.append(f"За сегодня: {day_total.kcal:.0f}" + (f" из {targets.kcal} ккал" if targets.kcal else " ккал"))
    await message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Отменить", callback_data="fd:" + ",".join(map(str, ids)))
        ]]),
    )


@router.message(Command("eat"))
async def eat(message: Message, command: CommandObject):
    if not command.args:
        await message.answer("Напишите, что съели: /eat тарелка плова и чай с сахаром\n"
                             "Или пришлите фото блюда с подписью «еда».")
        return
    await message.answer("⏳ Считаю калории…")
    try:
        estimate = await diary.estimate_text(command.args)
    except AIError as e:
        await message.answer(f"Не получилось оценить: {e}")
        return
    await _save_estimate(message, estimate)


@router.callback_query(F.data.startswith("fd:"))
async def undo_food(cb: CallbackQuery):
    ids = [int(x) for x in cb.data[3:].split(",") if x]
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        for entry_id in ids:
            entry = await session.get(FoodEntry, entry_id)
            if entry and entry.user_id == user.id:
                await session.delete(entry)
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Запись удалена")


@router.message(Command("today"))
async def today(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        day = await diary.local_today(session, user)
        entries = await diary.day_entries(session, user.id, day)
        t = diary.totals(entries)
        targets = compute_targets(await session.get(HealthProfile, user.id),
                                  await diary.latest_weight(session, user.id), day)
    lines = [f"🍽 Сегодня: {t.kcal:.0f}" + (f" из {targets.kcal} ккал" if targets.kcal else " ккал")]
    if targets.kcal:
        lines.append(f"Б {t.protein_g:.0f}/{targets.protein_g} · Ж {t.fat_g:.0f}/{targets.fat_g} · "
                     f"У {t.carbs_g:.0f}/{targets.carbs_g} г")
    else:
        lines.append("Чтобы посчитать норму, заполните профиль в приложении («Здоровье» → «Профиль»).")
    for e in entries:
        lines.append(f"• {MEAL_TITLE[e.meal.value]}: {e.title} — {e.kcal:.0f} ккал")
    if not entries:
        lines.append("Записей пока нет: /eat …")
    await message.answer("\n".join(lines))


@router.message(Command("weight"))
async def weight(message: Message, command: CommandObject):
    try:
        value = float((command.args or "").replace(",", ".").strip())
        assert 25 <= value <= 300
    except (ValueError, AssertionError):
        await message.answer("Напишите вес в кг: /weight 72.5")
        return
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        day = await diary.local_today(session, user)
        prev = await diary.latest_weight(session, user.id)
        entry = await session.scalar(select(WeightEntry).where(WeightEntry.user_id == user.id, WeightEntry.day == day))
        if entry:
            entry.weight_kg = value
        else:
            session.add(WeightEntry(user_id=user.id, day=day, weight_kg=value))
        await session.commit()
    diff = f" ({value - prev:+.1f} кг)" if prev and entry is None else ""
    await message.answer(f"⚖️ Записал: {value:.1f} кг{diff}")


@router.message(Command("recipes"))
async def recipes(message: Message):
    await message.answer("⏳ Подбираю рецепты из купленного…")
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        household, _ = await active_household(session, user)
        await session.commit()
        try:
            report = await build_recipes(session, household)
        except AIError as e:
            await message.answer(f"Не получилось: {e}")
            return
    if report is None:
        await message.answer("За последние 2 недели нет чеков с едой — пришлите чек, и я подскажу, что приготовить.")
        return
    for r in report.data["recipes"]:
        lines = [f"👩‍🍳 {r['title']} — {r['minutes']} мин, {r['kcal_per_serving']} ккал/порция",
                 "Из купленного: " + ", ".join(r["uses"])]
        if r["need_to_buy"]:
            lines.append("Докупить: " + ", ".join(r["need_to_buy"]))
        lines += [f"{i}. {step}" for i, step in enumerate(r["steps"], 1)]
        lines.append(f"🥗 {r['healthy_note']}")
        await message.answer("\n".join(lines))


@router.message(Command("tips"))
async def tips(message: Message, command: CommandObject):
    arg = (command.args or "").strip().lower()
    if arg not in ("on", "off"):
        await message.answer("Советы «чем заменить» после чека: /tips on — включить, /tips off — выключить.")
        return
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        profile = await session.get(HealthProfile, user.id)
        if profile is None:
            profile = HealthProfile(user_id=user.id)
            session.add(profile)
        profile.tips_enabled = arg == "on"
        await session.commit()
    await message.answer("Советы включены 🥗" if arg == "on" else "Хорошо, больше не буду давать советы по продуктам.")


@router.message(Command("family"))
@router.message(F.text == "👨‍👩‍👧 Семья")
async def family(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        current, _ = await active_household(session, user)
        await session.commit()
        households = await list_user_households(session, user.id)
    lines = []
    buttons = []
    for h, role in households:
        mark = "✅ " if h.id == current.id else ""
        members = ", ".join(f"{m.user.name or 'без имени'} ({m.role.value})" for m in h.members)
        lines.append(f"{mark}«{h.name}» — {members}")
        if h.id != current.id:
            buttons.append([InlineKeyboardButton(text=f"Перейти в «{h.name}»", callback_data=f"hh:{h.id}")])
    buttons.append([InlineKeyboardButton(text="➕ Пригласить", callback_data="invite")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def _invite_text(tg_user) -> str:
    async with SessionLocal() as session:
        user = await _user(session, tg_user)
        household, role = await active_household(session, user)
        if not role_at_least(role, Role.admin):
            await session.commit()
            return "Приглашать может только владелец или администратор."
        invite = await create_invite(session, household.id, user.id)
        await session.commit()
    link = telegram_invite_link(invite.code)
    return (
        f"Приглашение в «{household.name}» (действует 3 дня, до 5 человек):\n"
        + (f"{link}\n" if link else "")
        + f"Код: {invite.code}"
    )


@router.message(Command("invite"))
async def invite(message: Message):
    await message.answer(await _invite_text(message.from_user))


@router.callback_query(F.data == "invite")
async def invite_cb(cb: CallbackQuery):
    await cb.message.answer(await _invite_text(cb.from_user))
    await cb.answer()


@router.callback_query(F.data.startswith("hh:"))
async def switch_household(cb: CallbackQuery):
    household_id = int(cb.data.split(":")[1])
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        if await get_membership(session, household_id, user.id) is None:
            await cb.answer("Нет доступа", show_alert=True)
            return
        user.active_household_id = household_id
        await session.commit()
    await cb.message.answer("Готово, новые чеки будут попадать в выбранное хозяйство.")
    await cb.answer()


async def _own_receipt(session, tg_user, receipt_id: int) -> tuple[Receipt | None, User]:
    user = await _user(session, tg_user)
    receipt = await session.get(Receipt, receipt_id)
    if receipt is None:
        return None, user
    member = await get_membership(session, receipt.household_id, user.id)
    if member is None:
        return None, user
    return receipt, user


@router.callback_query(F.data.startswith("items:"))
async def items_cb(cb: CallbackQuery):
    async with SessionLocal() as session:
        receipt, _ = await _own_receipt(session, cb.from_user, int(cb.data.split(":")[1]))
        if receipt is None:
            await cb.answer("Чек не найден", show_alert=True)
            return
        lines = [f"🧾 Чек №{receipt.id}"]
        for it in receipt.items:
            cat = it.category.name_ru if it.category else "—"
            qty = f"{it.quantity.normalize()} {'кг' if it.unit == 'kg' else 'л' if it.unit == 'l' else 'шт'}"
            lines.append(f"• {it.raw_name} — {qty}, {money(it.total, receipt.currency)} [{cat}]")
    text = "\n".join(lines)
    for i in range(0, len(text), 4000):
        await cb.message.answer(text[i : i + 4000])
    await cb.answer()


@router.callback_query(F.data.startswith("del:"))
async def delete_cb(cb: CallbackQuery):
    async with SessionLocal() as session:
        receipt, user = await _own_receipt(session, cb.from_user, int(cb.data.split(":")[1]))
        if receipt is None:
            await cb.answer("Чек не найден", show_alert=True)
            return
        member = await get_membership(session, receipt.household_id, user.id)
        if receipt.user_id != user.id and member.role not in (Role.owner, Role.admin):
            await cb.answer("Можно удалить только свой чек", show_alert=True)
            return
        await session.delete(receipt)
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer("🗑 Чек удалён")
    await cb.answer()


@router.message(F.text)
async def text(message: Message):
    value = message.text.strip()
    if is_fiscal_qr(value):
        await _submit(message, qr_text=value)
        return
    await message.answer("Пришлите фото чека 📸 или ссылку из его QR-кода. /help — подсказка.")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    token = get_settings().telegram_bot_token
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN не задан")
    bot = Bot(token)
    await bot.set_my_commands([
        BotCommand(command="stats", description="Расходы за месяц"),
        BotCommand(command="budget", description="Лимиты на месяц"),
        BotCommand(command="goals", description="Копилки"),
        BotCommand(command="list", description="Список покупок"),
        BotCommand(command="add", description="Добавить в список: /add молоко, хлеб"),
        BotCommand(command="report", description="Отчёт за неделю"),
        BotCommand(command="leftover", description="Остаток лимита в копилку"),
        BotCommand(command="eat", description="Записать еду: /eat плов и чай"),
        BotCommand(command="today", description="Питание за сегодня"),
        BotCommand(command="weight", description="Записать вес: /weight 72.5"),
        BotCommand(command="recipes", description="Что приготовить из купленного"),
        BotCommand(command="family", description="Семья и хозяйства"),
        BotCommand(command="invite", description="Пригласить члена семьи"),
        BotCommand(command="help", description="Как пользоваться"),
    ])
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
