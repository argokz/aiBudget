"""Еженедельный отчёт «где утекают деньги».

Цифры считаем сами (без ИИ), Claude по ним пишет короткий понятный разбор и советы.
В Claude уходят только агрегаты: суммы, категории, магазины — без имён и состава семьи.
Если ИИ недоступен — отчёт собирается по шаблону.
"""

import json
import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.i18n import AI_LANGUAGE, MONTHS_GEN, category_name, norm_lang, t
from app.models import Household, Report, SavingsGoal, WishDecision, WishlistItem
from app.services import analytics
from app.services.ai import client as ai
from app.services.budgets import budget_statuses
from app.services.goals import goal_status
from app.services.prices.compare import savings_opportunities
from app.services.receipts.summary import money
from app.services.tz import country_tz

log = logging.getLogger(__name__)

class Insight(BaseModel):
    title: str = Field(description="Короткий заголовок наблюдения, до 50 символов")
    text: str = Field(description="1–2 предложения: что заметили и что конкретно сделать")
    saving: float | None = Field(description="Реалистичная экономия в месяц в валюте семьи, если применимо")


class WeeklyReportAI(BaseModel):
    headline: str = Field(description="Главный вывод недели одной фразой, до 80 символов")
    summary: str = Field(description="2–3 предложения об итогах недели")
    insights: list[Insight] = Field(description="От 1 до 3 самых полезных наблюдений")
    tip: str = Field(description="Один практичный совет на следующую неделю")


SYSTEM = """Ты — доброжелательный финансовый помощник семьи в приложении aiBudget (Казахстан и соседние страны).
По агрегированным данным о покупках за неделю напиши короткий отчёт на языке, указанном в запросе.

Правила:
- Опирайся только на переданные цифры, ничего не выдумывай. Суммы пиши с валютой (₸, сум, ₽…).
- Тон тёплый и поддерживающий, без морализаторства и стыда. Хвали за хорошее (уложились в лимит,
  отказались от покупки, вели список покупок).
- Советы конкретные и выполнимые: «покупать воду упаковкой», «составлять список перед походом в магазин»,
  «сладкое — раз в неделю», а не «тратьте меньше».
- Про вредную еду — мягко, с акцентом на здоровье, а не на запреты.
- Экономию оценивай реалистично (в месяц), не больше трат в этой категории.
- Если в cheaper_elsewhere есть товары, которые в другом магазине заметно дешевле, — подскажи это конкретно.
- Если данных мало (1–2 чека), честно скажи это и предложи сканировать все чеки."""


def last_full_week(now: datetime, tz) -> tuple[date, date]:
    """Прошлая полная неделя пн–вс по местному времени: (понедельник, следующий понедельник)."""
    today = now.astimezone(tz).date()
    this_monday = today - timedelta(days=today.weekday())
    return this_monday - timedelta(days=7), this_monday


def _bounds(start: date, end: date, tz) -> tuple[datetime, datetime]:
    return (
        datetime(start.year, start.month, start.day, tzinfo=tz).astimezone(UTC),
        datetime(end.year, end.month, end.day, tzinfo=tz).astimezone(UTC),
    )


def _pct(cur: Decimal, prev: Decimal) -> float | None:
    return round(float((cur - prev) / prev * 100), 1) if prev else None


def period_title(start: date, end_exclusive: date, lang: str | None = "ru") -> str:
    months = MONTHS_GEN[norm_lang(lang)]
    last = end_exclusive - timedelta(days=1)
    if start.month == last.month:
        return f"{start.day}–{last.day} {months[last.month - 1]}"
    return f"{start.day} {months[start.month - 1]} – {last.day} {months[last.month - 1]}"


async def collect_facts(session: AsyncSession, household: Household, start: date, end: date) -> dict:
    tz = country_tz(household.country)
    week = await analytics.summary(session, household.id, *_bounds(start, end, tz))
    prev = await analytics.summary(session, household.id, *_bounds(start - timedelta(days=7), start, tz))
    month4 = await analytics.summary(session, household.id, *_bounds(start - timedelta(days=28), start, tz))
    prev_by_cat = {a.name: a.amount for a in prev.by_subcategory}

    s_utc, e_utc = _bounds(start, end, tz)
    refused = await session.scalar(
        select(func.coalesce(func.sum(WishlistItem.price), 0)).where(
            WishlistItem.household_id == household.id,
            WishlistItem.decision == WishDecision.refused,
            WishlistItem.decided_at >= s_utc,
            WishlistItem.decided_at < e_utc,
        )
    )
    goals = (
        await session.scalars(
            select(SavingsGoal).where(SavingsGoal.household_id == household.id, SavingsGoal.archived.is_(False))
        )
    ).all()
    budgets = await budget_statuses(session, household)
    savings = await savings_opportunities(session, household, limit=3)

    f = float
    return {
        "period": {"start": start.isoformat(), "end": (end - timedelta(days=1)).isoformat()},
        "currency": household.currency,
        "receipts": week.receipts,
        "total": f(week.total),
        "prev_week_total": f(prev.total),
        "change_vs_prev_week_pct": _pct(week.total, prev.total),
        "avg_week_last_4": round(f(month4.total) / 4, 2) if month4.receipts else None,
        "categories": [
            {
                "name": a.name,
                "slug": a.key,
                "amount": f(a.amount),
                "prev_week": f(prev_by_cat.get(a.name, Decimal(0))),
                "change_pct": _pct(a.amount, prev_by_cat.get(a.name, Decimal(0))),
            }
            for a in week.by_subcategory[:8]
        ],
        "impulse_total": f(week.impulse_total),
        "unplanned_total": f(week.unplanned_total),
        "unhealthy_food_total": f(week.nutrition.unhealthy_amount),
        "nutrition": {"kcal": week.nutrition.kcal, "sugar_g": week.nutrition.sugar_g},
        "top_stores": [{"name": a.name, "amount": f(a.amount)} for a in week.by_store[:3]],
        "budgets_this_month": [
            {"name": b.category_name, "percent": b.percent, "level": b.level, "forecast_over": b.forecast_over}
            for b in budgets
        ],
        "goals": [
            {
                "name": g.name,
                "percent": (st := goal_status(g)).percent,
                "monthly_needed": f(st.monthly_needed) if st.monthly_needed else None,
                "on_track": st.on_track,
            }
            for g in goals
        ],
        "wishlist_refused_this_week": f(refused or 0),
        "cheaper_elsewhere": [
            {"product": x.product_name, "cheaper_store": x.best.store_name, "diff_pct": x.diff_pct,
             "monthly_saving": f(x.monthly_saving)}
            for x in savings
        ],
    }


def _cat(c: dict, lang: str) -> str:
    return category_name(c.get("slug"), lang, c["name"]) if c.get("slug") else t(lang, c["name"])


def fallback_report(facts: dict, lang: str | None = "ru") -> WeeklyReportAI:
    """Отчёт по шаблону, если ИИ недоступен (и для старых отчётов на другом языке)."""
    cur = facts["currency"]
    change = facts["change_vs_prev_week_pct"]
    trend = "" if change is None else t(
        lang, ", на {0}% больше прошлой недели" if change > 0 else ", на {0}% меньше прошлой недели", f"{abs(change):.0f}"
    )
    insights = []
    rising = [c for c in facts["categories"] if c["change_pct"] and c["change_pct"] >= 30 and c["amount"] >= 1000]
    if rising:
        c = max(rising, key=lambda x: x["amount"] - x["prev_week"])
        insights.append(Insight(
            title=t(lang, "Выросли траты: {0}", _cat(c, lang)),
            text=t(lang, "{0} против {1} неделей раньше.", money(c["amount"], cur), money(c["prev_week"], cur)),
            saving=None,
        ))
    if facts["impulse_total"] > 0:
        insights.append(Insight(
            title=t(lang, "Спонтанные покупки"),
            text=t(lang, "{0} ушло на сладкое, снеки, напитки и подобное. Попробуйте правило «сначала список, потом магазин».",
                   money(facts["impulse_total"], cur)),
            saving=round(facts["impulse_total"] * 4 * 0.3),
        ))
    if facts.get("cheaper_elsewhere"):
        c = facts["cheaper_elsewhere"][0]
        insights.append(Insight(
            title=t(lang, "Можно дешевле"),
            text=t(lang, "«{0}» в {1} на {2}% дешевле, чем вы обычно платите.", c["product"], c["cheaper_store"],
                   f"{c['diff_pct']:.0f}"),
            saving=c["monthly_saving"],
        ))
    if facts["wishlist_refused_this_week"] > 0:
        insights.append(Insight(
            title=t(lang, "Отличное решение 💪"),
            text=t(lang, "Отказались от покупок на {0}.", money(facts["wishlist_refused_this_week"], cur)),
            saving=None,
        ))
    return WeeklyReportAI(
        headline=t(lang, "Неделя: {0}", money(facts["total"], cur) + trend),
        summary=t(lang, "Чеков: {0}. Больше всего потратили на «{1}».", facts["receipts"], _cat(facts["categories"][0], lang))
        if facts["categories"] else t(lang, "Чеков: {0}.", facts["receipts"]),
        insights=insights[:3],
        tip=t(lang, "Сканируйте все чеки семьи — чем полнее данные, тем точнее советы."),
    )


def empty_report(lang: str | None = "ru") -> WeeklyReportAI:
    return WeeklyReportAI(
        headline=t(lang, "На прошлой неделе чеков не было"),
        summary=t(lang, "Сканируйте чеки — и в понедельник придёт разбор трат с советами."),
        insights=[],
        tip=t(lang, "Чек можно сфотографировать или отсканировать его QR-код прямо в приложении или в боте."),
    )


async def _write(facts: dict, lang: str, household_id: int) -> tuple[WeeklyReportAI, bool]:
    """Текст отчёта на языке lang: Claude по цифрам, при сбое — шаблон. Возвращает (отчёт, писал ли ИИ)."""
    if facts["receipts"] == 0:
        return empty_report(lang), False
    try:
        content = await ai.parse(
            WeeklyReportAI,
            AI_LANGUAGE[lang] + "\n\nДанные за неделю (JSON):\n" + json.dumps(facts, ensure_ascii=False),
            system=SYSTEM,
            model=get_settings().claude_model,
            effort="medium",
        )
        content.insights = content.insights[:3]
        return content, True
    except ai.AIError as e:
        log.warning("weekly report AI failed for household %s: %s", household_id, e)
        return fallback_report(facts, lang), False


def report_versions(report: Report) -> dict[str, dict]:
    """{язык: {"report": …, "ai": …}}; старые отчёты (до локализации) — русские."""
    return report.data.get("langs") or {"ru": {"report": report.data["report"], "ai": report.ai}}


def report_content(report: Report, lang: str | None) -> tuple[WeeklyReportAI, bool]:
    """Отчёт на языке lang без вызова ИИ: готовая версия или шаблон по сохранённым цифрам."""
    version = report_versions(report).get(norm_lang(lang))
    if version:
        return WeeklyReportAI.model_validate(version["report"]), version["ai"]
    facts = report.data["facts"]
    return (fallback_report(facts, lang) if facts["receipts"] else empty_report(lang)), False


async def ensure_language(session: AsyncSession, report: Report, lang: str | None) -> Report:
    """Дописать версию отчёта на языке lang (один вызов Claude на язык)."""
    lang = norm_lang(lang)
    versions = report_versions(report)
    if lang in versions:
        return report
    content, used_ai = await _write(report.data["facts"], lang, report.household_id)
    versions = {**versions, lang: {"report": content.model_dump(), "ai": used_ai}}
    report.data = {k: v for k, v in report.data.items() if k != "report"} | {"langs": versions}
    await session.commit()
    return report


async def build_weekly_report(
    session: AsyncSession, household: Household, now: datetime | None = None, force: bool = False,
    lang: str | None = "ru",
) -> Report:
    """Отчёт за прошлую неделю на языке lang (другие языки дописываются по запросу)."""
    lang = norm_lang(lang)
    tz = country_tz(household.country)
    start, end = last_full_week(now or datetime.now(UTC), tz)
    existing = await session.scalar(
        select(Report).where(Report.household_id == household.id, Report.kind == "weekly", Report.period_start == start)
    )
    if existing and not force:
        return await ensure_language(session, existing, lang)

    facts = await collect_facts(session, household, start, end)
    content, used_ai = await _write(facts, lang, household.id)
    data = {"facts": facts, "langs": {lang: {"report": content.model_dump(), "ai": used_ai}}}
    if existing:
        existing.data, existing.ai, existing.sent_at = data, used_ai, None
        report = existing
    else:
        report = Report(household_id=household.id, kind="weekly", period_start=start, period_end=end,
                        data=data, ai=used_ai)
        session.add(report)
    await session.commit()
    return report


def report_text(report: Report, currency: str, lang: str | None = "ru") -> str:
    r, _ = report_content(report, lang)
    title = period_title(report.period_start, report.period_end, lang)
    lines = [t(lang, "📅 Неделя {0}", title), "", r.headline, r.summary]
    for i in r.insights:
        saving = t(lang, " (≈ {0} в месяц)", money(i.saving, currency)) if i.saving else ""
        lines += ["", f"• {i.title}{saving}", i.text]
    lines += ["", f"💡 {r.tip}"]
    return "\n".join(lines)
