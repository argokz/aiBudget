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
from app.i18n import LANG_TITLES, LANGS, category_name, localize_text, t, unit_label, variants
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
from app.services.nutrition.recipes import build_recipes, recipes_for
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

def main_kb(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t(lang, "📊 Статистика")), KeyboardButton(text=t(lang, "💰 Лимиты"))],
            [KeyboardButton(text=t(lang, "🎯 Копилки")), KeyboardButton(text=t(lang, "🛒 Список"))],
            [KeyboardButton(text=t(lang, "👨‍👩‍👧 Семья"))],
            [KeyboardButton(text=t(lang, "📍 Я в магазине"), request_location=True)],
        ],
        resize_keyboard=True,
    )


HELP = (
    "Я веду семейный бюджет по чекам.\n\n"
    "📸 Пришлите фото чека (лучше целиком, с QR-кодом) — я распознаю покупки, категории, калорийность и магазин.\n"
    "🔗 Можно прислать ссылку из QR-кода чека.\n"
    "📍 Отправьте геолокацию перед фото — так я точнее определю магазин.\n\n"
    "/stats — расходы за месяц\n/budget — лимиты\n/goals — копилки\n"
    "/list — список покупок, /add молоко, хлеб — добавить\n/report — отчёт за неделю\n"
    "/leftover — остаток лимита в копилку\n\n"
    "🍽 Питание: /eat плов и чай — записать съеденное (или фото блюда с подписью «еда»), "
    "/today — итог дня, /weight 72.5 — вес, /recipes — что приготовить из купленного, /tips off — без советов\n"
    "/family — семья и приглашения\n/invite — пригласить члена семьи\n/lang — язык"
)


async def _user(session, message_from) -> User:
    user, _ = await get_or_create_tg_user(
        session, message_from.id, message_from.full_name, message_from.language_code
    )
    return user


async def _lang(tg_user) -> str:
    async with SessionLocal() as session:
        user = await _user(session, tg_user)
        await session.commit()
        return user.language


def _recent_location(tg_id: int) -> tuple[float | None, float | None]:
    loc = _last_location.get(tg_id)
    if loc and time.time() - loc[2] < LOCATION_TTL:
        return loc[0], loc[1]
    return None, None


@router.message(CommandStart())
async def start(message: Message, command: CommandObject):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        text = t(lang, HELP)
        if command.args and command.args.startswith("join_"):
            try:
                household = await accept_invite(session, command.args.removeprefix("join_"), user)
                text = t(lang, "✅ Вы присоединились к «{0}». Чеки теперь попадают в общий бюджет.", household.name) + "\n\n" + text
            except InviteError as e:
                text = "⚠️ " + localize_text(lang, str(e)) + "\n\n" + text
        else:
            await active_household(session, user)
        await session.commit()
    await message.answer(text, reply_markup=main_kb(lang))


@router.message(Command("help"))
async def help_(message: Message):
    lang = await _lang(message.from_user)
    await message.answer(t(lang, HELP), reply_markup=main_kb(lang))


@router.message(Command("lang"))
async def lang_menu(message: Message):
    lang = await _lang(message.from_user)
    buttons = [[InlineKeyboardButton(text=LANG_TITLES[code], callback_data=f"lang:{code}") for code in LANGS]]
    await message.answer(t(lang, "Выберите язык:"), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("lang:"))
async def lang_set(cb: CallbackQuery):
    code = cb.data.split(":")[1]
    if code not in LANGS:
        await cb.answer()
        return
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        user.language = code
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(t(code, "Язык: Русский"), reply_markup=main_kb(code))
    await cb.answer()


@router.message(F.location)
async def location(message: Message):
    _last_location[message.from_user.id] = (message.location.latitude, message.location.longitude, time.time())
    await message.answer(t(await _lang(message.from_user), "📍 Запомнил, где вы. Пришлите фото чека в течение 30 минут."))


async def _submit(message: Message, image: bytes | None = None, ext: str = "jpg", qr_text: str | None = None):
    lat, lon = _recent_location(message.from_user.id)
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        household, role = await active_household(session, user)
        if not role_at_least(role, Role.member):
            await message.answer(t(lang, "У вашей роли нет прав добавлять чеки в это хозяйство."))
            return
        await session.commit()
        try:
            receipt = await create_receipt(
                session, household.id, user.id, image=image, image_ext=ext, qr_text=qr_text, lat=lat, lon=lon
            )
        except ReceiptInputError as e:
            await message.answer("⚠️ " + localize_text(lang, str(e)))
            return
    await message.answer(t(lang, "⏳ Чек №{0} принят, распознаю… ({1})", receipt.id, household.name))
    await enqueue_receipt(receipt.id, notify=True)


FOOD_CAPTIONS = ("еда", "/eat", "eat", "тамақ")


@router.message(F.photo)
async def photo(message: Message, bot: Bot):
    buf = io.BytesIO()
    await bot.download(message.photo[-1], destination=buf)
    caption = (message.caption or "").strip()
    if caption.lower().startswith(FOOD_CAPTIONS):
        lang = await _lang(message.from_user)
        await message.answer(t(lang, "⏳ Смотрю, что на тарелке…"))
        comment = caption.split(maxsplit=1)[1] if " " in caption else None
        try:
            estimate = await diary.estimate_photo(buf.getvalue(), comment, lang)
        except AIError as e:
            await message.answer(t(lang, "Не получилось оценить: {0}", localize_text(lang, str(e))))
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
@router.message(F.text.in_(variants("📊 Статистика")))
async def stats(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        household, _ = await active_household(session, user)
        await session.commit()
        now = datetime.now(UTC)
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        s = await analytics.summary(session, household.id, start, now)
    cur = household.currency
    if not s.receipts:
        await message.answer(t(lang, "В этом месяце чеков пока нет. Пришлите фото чека 📸"))
        return
    lines = [
        f"📊 {household.name}, {start:%m.%Y}",
        t(lang, "Потрачено: {0} · чеков: {1} · средний чек: {2}", money(s.total, cur), s.receipts,
          money(s.avg_receipt, cur)),
        "",
    ]
    lines += [f"• {category_name(a.key, lang, a.name)}: {money(a.amount, cur)} ({a.share:.0%})"
              for a in s.by_category[:8]]
    if len(s.by_member) > 1:
        lines += ["", t(lang, "По членам семьи:")] + [f"• {a.name}: {money(a.amount, cur)}" for a in s.by_member]
    if s.impulse_total:
        lines += ["", t(lang, "⚡ Спонтанные покупки: {0}", money(s.impulse_total, cur))]
    n = s.nutrition
    if n.kcal:
        lines += ["", t(lang, "🍽 Куплено еды: ~{0} ккал · Б {1} · Ж {2} · У {3} г", f"{n.kcal:,.0f}".replace(",", " "),
                        f"{n.protein_g:.0f}", f"{n.fat_g:.0f}", f"{n.carbs_g:.0f}")]
        if n.unhealthy_amount:
            lines.append(t(lang, "🍩 На вредную еду: {0}", money(n.unhealthy_amount, cur)))
    await message.answer("\n".join(lines))


@router.message(Command("budget"))
@router.message(F.text.in_(variants("💰 Лимиты")))
async def budget(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        household, _ = await active_household(session, user)
        await session.commit()
        statuses = await budget_statuses(session, household)
    if not statuses:
        await message.answer(t(lang, "Лимиты не заданы. Настройте их в приложении: «Деньги» → «Лимиты»."))
        return
    cur = household.currency
    icon = {"ok": "🟢", "warning": "🟡", "over": "🔴"}
    lines = [t(lang, "💰 Лимиты на месяц — {0}", household.name)]
    for st in statuses:
        name = category_name(st.category_slug, lang, "Все расходы")
        line = (f"{icon[st.level]} {name}: {t(lang, '{0} из {1}', money(st.spent, cur), money(st.limit, cur))} "
                f"({st.percent:.0f}%)")
        if st.daily_allowance is not None and st.level != "over":
            line += t(lang, " · ~{0}/день", money(st.daily_allowance, cur))
        if st.forecast_over and st.level != "over":
            line += "\n   " + t(lang, "⚠️ при таком темпе выйдет {0}", money(st.forecast, cur))
        lines.append(line)
    await message.answer("\n".join(lines))


@router.message(Command("goals"))
@router.message(F.text.in_(variants("🎯 Копилки")))
async def goals(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        household, _ = await active_household(session, user)
        await session.commit()
        items = (
            await session.scalars(
                select(SavingsGoal).where(SavingsGoal.household_id == household.id, SavingsGoal.archived.is_(False))
            )
        ).all()
        cur = household.currency
        lines = [t(lang, "🎯 Копилки — {0}", household.name)]
        for g in items:
            st = goal_status(g)
            line = (f"{g.emoji} {g.name}: {t(lang, '{0} из {1}', money(st.saved, cur), money(g.target_amount, cur))} "
                    f"({st.percent:.0f}%)")
            if st.monthly_needed:
                line += "\n   " + t(lang, "откладывать по {0}/мес до {1}", money(st.monthly_needed, cur),
                                     f"{g.deadline:%d.%m.%Y}")
            lines.append(line)
    if len(lines) == 1:
        lines.append(t(lang, "Пока нет ни одной. Создайте копилку в приложении: «Деньги» → «Копилки»."))
    await message.answer("\n".join(lines))


@router.message(Command("list"))
@router.message(F.text.in_(variants("🛒 Список")))
async def shopping(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        household, _ = await active_household(session, user)
        await session.commit()
        items = await open_items(session, household.id)
    if not items:
        await message.answer(t(
            lang,
            "🛒 Список покупок пуст.\nДобавьте: /add молоко, хлеб, яйца\n"
            "Когда пришлёте чек, купленное вычеркнется само, а всё, чего не было в списке, попадёт в «незапланированное».",
        ))
        return
    buttons = [[InlineKeyboardButton(text=f"✔ {i.title}", callback_data=f"sl:{i.id}")] for i in items[:30]]
    await message.answer(
        t(lang, "🛒 Список покупок — {0} ({1}):\nНажмите, чтобы вычеркнуть. Добавить: /add …", household.name, len(items)),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.message(Command("add"))
async def shopping_add(message: Message, command: CommandObject):
    titles = [t.strip()[:120] for t in (command.args or "").replace("\n", ",").split(",") if t.strip()]
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        if not titles:
            await session.commit()
            await message.answer(t(lang, "Напишите, что купить: /add молоко, хлеб, яйца"))
            return
        household, _ = await active_household(session, user)
        for t in titles:
            session.add(ShoppingListItem(household_id=household.id, title=t, added_by=user.id))
        await session.commit()
    await message.answer(t(lang, "🛒 Добавлено: {0}", ", ".join(titles)))


@router.callback_query(F.data.startswith("sl:"))
async def shopping_check(cb: CallbackQuery):
    async with SessionLocal() as session:
        user = await _user(session, cb.from_user)
        item = await session.get(ShoppingListItem, int(cb.data.split(":")[1]))
        if item is None or await get_membership(session, item.household_id, user.id) is None:
            await cb.answer(t(user.language, "Не найдено"), show_alert=True)
            return
        item.checked_at = datetime.now(UTC)
        title = item.title
        await session.commit()
    await cb.answer(t(user.language, "Вычеркнуто: {0}", title))


@router.message(Command("report"))
async def weekly(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        await message.answer(t(user.language, "⏳ Готовлю отчёт за прошлую неделю…"))
        household, _ = await active_household(session, user)
        await session.commit()
        report = await build_weekly_report(session, household, lang=user.language)
        text = report_text(report, household.currency, user.language)
    await message.answer(text)


@router.message(Command("leftover"))
async def leftover(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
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
        await message.answer(t(lang, "Остаток за {0} уже в копилке: {1} 👍", prev.key, money(left.transferred, cur)))
        return
    if left.amount <= 0:
        await message.answer(t(lang, "За {0} остатка по лимитам нет. В этом месяце получится! 💪", prev.key))
        return
    if not goals_ or not role_at_least(role, Role.member):
        await message.answer(t(lang, "Остаток за {0}: {1}. Создайте копилку в приложении.", prev.key,
                               money(left.amount, cur)))
        return
    buttons = [[InlineKeyboardButton(text=f"{g.emoji} {g.name}", callback_data=f"lo:{prev.key}:{g.id}")] for g in goals_]
    await message.answer(
        t(lang, "🎉 За {0} осталось {1} от лимитов. В какую копилку отправить?", prev.key, money(left.amount, cur)),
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
            await cb.answer(t(user.language, "Нет доступа"), show_alert=True)
            return
        household = await session.get(Household, goal.household_id)
        try:
            left = await transfer_leftover(session, household, Month.parse(month_key), goal, user.id)
        except GoalError as e:
            await cb.answer(localize_text(user.language, str(e)), show_alert=True)
            return
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(f"✅ {money(left.transferred, household.currency)} → {goal.emoji} {goal.name}")
    await cb.answer()


MEAL_TITLE = {"breakfast": "Завтрак", "lunch": "Обед", "dinner": "Ужин", "snack": "Перекус"}


def meal_title(meal: str, lang: str) -> str:
    return t(lang, MEAL_TITLE[meal])


async def _save_estimate(message: Message, estimate) -> None:
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        if not estimate.is_food or not estimate.items:
            await session.commit()
            await message.answer(t(lang, "Не вижу еды 🤔 Опишите, что съели: /eat тарелка плова и чай с сахаром"))
            return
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
    lines = [f"🍽 {meal_title(meal.value, lang)}:"]
    lines += [t(lang, "• {0} (~{1} г) — {2} ккал", it.title, f"{it.grams:.0f}", f"{it.kcal:.0f}") for it in estimate.items]
    if estimate.note:
        lines.append(f"ℹ️ {estimate.note}")
    lines.append("")
    lines.append(t(lang, "За сегодня: {0} из {1} ккал", f"{day_total.kcal:.0f}", targets.kcal) if targets.kcal
                 else t(lang, "За сегодня: {0} ккал", f"{day_total.kcal:.0f}"))
    await message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=t(lang, "Отменить"), callback_data="fd:" + ",".join(map(str, ids)))
        ]]),
    )


@router.message(Command("eat"))
async def eat(message: Message, command: CommandObject):
    lang = await _lang(message.from_user)
    if not command.args:
        await message.answer(t(lang, "Напишите, что съели: /eat тарелка плова и чай с сахаром\n"
                                     "Или пришлите фото блюда с подписью «еда»."))
        return
    await message.answer(t(lang, "⏳ Считаю калории…"))
    try:
        estimate = await diary.estimate_text(command.args, lang)
    except AIError as e:
        await message.answer(t(lang, "Не получилось оценить: {0}", localize_text(lang, str(e))))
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
    await cb.answer(t(user.language, "Запись удалена"))


@router.message(Command("today"))
async def today(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        day = await diary.local_today(session, user)
        entries = await diary.day_entries(session, user.id, day)
        tot = diary.totals(entries)
        targets = compute_targets(await session.get(HealthProfile, user.id),
                                  await diary.latest_weight(session, user.id), day)
    lang = user.language
    kcal = f"{tot.kcal:.0f}"
    lines = [t(lang, "🍽 Сегодня: {0} из {1} ккал", kcal, targets.kcal) if targets.kcal
             else t(lang, "🍽 Сегодня: {0} ккал", kcal)]
    if targets.kcal:
        lines.append(t(lang, "Б {0}/{1} · Ж {2}/{3} · У {4}/{5} г", f"{tot.protein_g:.0f}", targets.protein_g,
                       f"{tot.fat_g:.0f}", targets.fat_g, f"{tot.carbs_g:.0f}", targets.carbs_g))
    else:
        lines.append(t(lang, "Чтобы посчитать норму, заполните профиль в приложении («Здоровье» → «Профиль»)."))
    for e in entries:
        lines.append(t(lang, "• {0}: {1} — {2} ккал", meal_title(e.meal.value, lang), e.title, f"{e.kcal:.0f}"))
    if not entries:
        lines.append(t(lang, "Записей пока нет: /eat …"))
    await message.answer("\n".join(lines))


@router.message(Command("weight"))
async def weight(message: Message, command: CommandObject):
    try:
        value = float((command.args or "").replace(",", ".").strip())
        assert 25 <= value <= 300
    except (ValueError, AssertionError):
        await message.answer(t(await _lang(message.from_user), "Напишите вес в кг: /weight 72.5"))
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
    lang = user.language
    diff = t(lang, " ({0} кг)", f"{value - prev:+.1f}") if prev and entry is None else ""
    await message.answer(t(lang, "⚖️ Записал: {0} кг{1}", f"{value:.1f}", diff))


@router.message(Command("recipes"))
async def recipes(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        await message.answer(t(lang, "⏳ Подбираю рецепты из купленного…"))
        household, _ = await active_household(session, user)
        await session.commit()
        try:
            report = await build_recipes(session, household, lang=lang)
        except AIError as e:
            await message.answer(t(lang, "Не получилось: {0}", localize_text(lang, str(e))))
            return
    if report is None:
        await message.answer(t(lang, "За последние 2 недели нет чеков с едой — пришлите чек, и я подскажу, что приготовить."))
        return
    for r in recipes_for(report, lang):
        lines = [t(lang, "👩‍🍳 {0} — {1} мин, {2} ккал/порция", r["title"], r["minutes"], r["kcal_per_serving"]),
                 t(lang, "Из купленного: {0}", ", ".join(r["uses"]))]
        if r["need_to_buy"]:
            lines.append(t(lang, "Докупить: {0}", ", ".join(r["need_to_buy"])))
        lines += [f"{i}. {step}" for i, step in enumerate(r["steps"], 1)]
        lines.append(f"🥗 {r['healthy_note']}")
        await message.answer("\n".join(lines))


@router.message(Command("tips"))
async def tips(message: Message, command: CommandObject):
    arg = (command.args or "").strip().lower()
    if arg not in ("on", "off"):
        await message.answer(t(await _lang(message.from_user),
                               "Советы «чем заменить» после чека: /tips on — включить, /tips off — выключить."))
        return
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        profile = await session.get(HealthProfile, user.id)
        if profile is None:
            profile = HealthProfile(user_id=user.id)
            session.add(profile)
        profile.tips_enabled = arg == "on"
        await session.commit()
    await message.answer(t(user.language, "Советы включены 🥗" if arg == "on"
                           else "Хорошо, больше не буду давать советы по продуктам."))


@router.message(Command("family"))
@router.message(F.text.in_(variants("👨‍👩‍👧 Семья")))
async def family(message: Message):
    async with SessionLocal() as session:
        user = await _user(session, message.from_user)
        lang = user.language
        current, _ = await active_household(session, user)
        await session.commit()
        households = await list_user_households(session, user.id)
    lines = []
    buttons = []
    for h, role in households:
        mark = "✅ " if h.id == current.id else ""
        members = ", ".join(f"{m.user.name or t(lang, 'без имени')} ({m.role.value})" for m in h.members)
        lines.append(f"{mark}«{h.name}» — {members}")
        if h.id != current.id:
            buttons.append([InlineKeyboardButton(text=t(lang, "Перейти в «{0}»", h.name), callback_data=f"hh:{h.id}")])
    buttons.append([InlineKeyboardButton(text=t(lang, "➕ Пригласить"), callback_data="invite")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def _invite_text(tg_user) -> str:
    async with SessionLocal() as session:
        user = await _user(session, tg_user)
        lang = user.language
        household, role = await active_household(session, user)
        if not role_at_least(role, Role.admin):
            await session.commit()
            return t(lang, "Приглашать может только владелец или администратор.")
        invite = await create_invite(session, household.id, user.id)
        await session.commit()
    link = telegram_invite_link(invite.code)
    return (
        t(lang, "Приглашение в «{0}» (действует 3 дня, до 5 человек):", household.name) + "\n"
        + (f"{link}\n" if link else "")
        + t(lang, "Код: {0}", invite.code)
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
            await cb.answer(t(user.language, "Нет доступа"), show_alert=True)
            return
        user.active_household_id = household_id
        await session.commit()
    await cb.message.answer(t(user.language, "Готово, новые чеки будут попадать в выбранное хозяйство."))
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
        receipt, user = await _own_receipt(session, cb.from_user, int(cb.data.split(":")[1]))
        lang = user.language
        if receipt is None:
            await cb.answer(t(lang, "Чек не найден"), show_alert=True)
            return
        lines = [f"🧾 {t(lang, 'Чек №{0}', receipt.id)}"]
        for it in receipt.items:
            cat = category_name(it.category.slug, lang) if it.category else "—"
            qty = f"{it.quantity.normalize()} {unit_label(it.unit, lang)}"
            lines.append(f"• {it.raw_name} — {qty}, {money(it.total, receipt.currency)} [{cat}]")
    text = "\n".join(lines)
    for i in range(0, len(text), 4000):
        await cb.message.answer(text[i : i + 4000])
    await cb.answer()


@router.callback_query(F.data.startswith("del:"))
async def delete_cb(cb: CallbackQuery):
    async with SessionLocal() as session:
        receipt, user = await _own_receipt(session, cb.from_user, int(cb.data.split(":")[1]))
        lang = user.language
        if receipt is None:
            await cb.answer(t(lang, "Чек не найден"), show_alert=True)
            return
        member = await get_membership(session, receipt.household_id, user.id)
        if receipt.user_id != user.id and member.role not in (Role.owner, Role.admin):
            await cb.answer(t(lang, "Можно удалить только свой чек"), show_alert=True)
            return
        await session.delete(receipt)
        await session.commit()
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(t(lang, "🗑 Чек удалён"))
    await cb.answer()


@router.message(F.text)
async def text(message: Message):
    value = message.text.strip()
    if is_fiscal_qr(value):
        await _submit(message, qr_text=value)
        return
    await message.answer(t(await _lang(message.from_user),
                           "Пришлите фото чека 📸 или ссылку из его QR-кода. /help — подсказка."))


COMMANDS = [
    ("stats", "Расходы за месяц"),
    ("budget", "Лимиты на месяц"),
    ("goals", "Копилки"),
    ("list", "Список покупок"),
    ("add", "Добавить в список: /add молоко, хлеб"),
    ("report", "Отчёт за неделю"),
    ("leftover", "Остаток лимита в копилку"),
    ("eat", "Записать еду: /eat плов и чай"),
    ("today", "Питание за сегодня"),
    ("weight", "Записать вес: /weight 72.5"),
    ("recipes", "Что приготовить из купленного"),
    ("family", "Семья и хозяйства"),
    ("invite", "Пригласить члена семьи"),
    ("lang", "Язык интерфейса"),
    ("help", "Как пользоваться"),
]


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    token = get_settings().telegram_bot_token
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN не задан")
    bot = Bot(token)
    for code in LANGS:  # меню команд на языке Telegram-клиента; ru — по умолчанию для остальных
        await bot.set_my_commands(
            [BotCommand(command=c, description=t(code, d)) for c, d in COMMANDS],
            language_code=None if code == "ru" else code,
        )
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
