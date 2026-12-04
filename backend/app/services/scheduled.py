"""Задачи по расписанию: еженедельный отчёт (пн утром) и напоминание об остатке лимита (1-го числа).

Запускаются arq-воркером (cron) или вручную: `python -m scripts.run_scheduled weekly|leftover`.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.i18n import t
from app.models import Household, HouseholdMember, Receipt, Role, SavingsGoal, User
from app.services.budgets import Month, month_leftover
from app.services.notify import send_telegram
from app.services.receipts.summary import money
from app.services.reports import build_weekly_report, ensure_language, report_text
from app.services.tz import country_tz

log = logging.getLogger(__name__)


async def _recipients(session, household_id: int, roles: tuple[Role, ...] | None = None) -> list[User]:
    q = (
        select(User)
        .join(HouseholdMember, HouseholdMember.user_id == User.id)
        .where(HouseholdMember.household_id == household_id, User.tg_id.is_not(None))
    )
    if roles:
        q = q.where(HouseholdMember.role.in_(roles))
    return list((await session.scalars(q)).all())


async def run_weekly_reports(now: datetime | None = None) -> int:
    """Отчёт всем семьям, у которых за последние 2 недели были чеки. Возвращает число отправленных."""
    now = now or datetime.now(UTC)
    sent = 0
    async with SessionLocal() as session:
        active = (
            await session.scalars(
                select(Household).where(
                    Household.id.in_(
                        select(Receipt.household_id).where(Receipt.created_at >= now - timedelta(days=14))
                    )
                )
            )
        ).all()
        for household in active:
            try:
                recipients = await _recipients(session, household.id)
                langs = list(dict.fromkeys(u.language for u in recipients)) or ["ru"]
                report = await build_weekly_report(session, household, now, lang=langs[0])
                if report.sent_at:
                    continue
                for lang in langs[1:]:  # каждый язык семьи — один раз
                    await ensure_language(session, report, lang)
                for user in recipients:
                    text = report_text(report, household.currency, user.language)
                    sent += await send_telegram(user.tg_id, f"«{household.name}»\n{text}")
                report.sent_at = datetime.now(UTC)
                await session.commit()
            except Exception:
                log.exception("weekly report failed for household %s", household.id)
                await session.rollback()
    return sent


async def run_month_start_nudges(now: datetime | None = None) -> int:
    """1-го числа: «в прошлом месяце остались деньги — отправьте в копилку»."""
    now = now or datetime.now(UTC)
    sent = 0
    async with SessionLocal() as session:
        households = (
            await session.scalars(
                select(Household).where(
                    Household.id.in_(select(SavingsGoal.household_id).where(SavingsGoal.archived.is_(False)))
                )
            )
        ).all()
        for household in households:
            tz = country_tz(household.country)
            first = now.astimezone(tz).replace(day=1)
            prev = Month.of(first - timedelta(days=1), tz)
            left = await month_leftover(session, household, prev)
            if left.amount <= 0 or left.transferred is not None:
                continue
            for user in await _recipients(session, household.id, (Role.owner, Role.admin, Role.member)):
                text = t(
                    user.language,
                    "🎉 «{0}»: в прошлом месяце вы уложились в лимит — осталось {1}.\n"
                    "Отправьте остаток в копилку: /leftover (или в приложении: «Деньги» → «Лимиты»).",
                    household.name,
                    money(left.amount, household.currency),
                )
                sent += await send_telegram(user.tg_id, text)
    return sent
