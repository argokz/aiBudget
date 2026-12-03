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
from app.models import Household, Report, SavingsGoal, WishDecision, WishlistItem
from app.services import analytics
from app.services.ai import client as ai
from app.services.budgets import budget_statuses
from app.services.goals import goal_status
from app.services.prices.compare import savings_opportunities
from app.services.receipts.summary import money
from app.services.tz import country_tz

log = logging.getLogger(__name__)

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
              "ноября", "декабря"]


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
По агрегированным данным о покупках за неделю напиши короткий отчёт на русском.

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


def period_title(start: date, end_exclusive: date) -> str:
    last = end_exclusive - timedelta(days=1)
    if start.month == last.month:
        return f"{start.day}–{last.day} {MONTHS_GEN[last.month - 1]}"
    return f"{start.day} {MONTHS_GEN[start.month - 1]} – {last.day} {MONTHS_GEN[last.month - 1]}"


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


def fallback_report(facts: dict) -> WeeklyReportAI:
    """Отчёт по шаблону, если ИИ недоступен."""
    cur = facts["currency"]
    change = facts["change_vs_prev_week_pct"]
    trend = "" if change is None else (f", на {abs(change):.0f}% {'больше' if change > 0 else 'меньше'} прошлой недели")
    insights = []
    rising = [c for c in facts["categories"] if c["change_pct"] and c["change_pct"] >= 30 and c["amount"] >= 1000]
    if rising:
        c = max(rising, key=lambda x: x["amount"] - x["prev_week"])
        insights.append(Insight(
            title=f"Выросли траты: {c['name']}",
            text=f"{money(c['amount'], cur)} против {money(c['prev_week'], cur)} неделей раньше.",
            saving=None,
        ))
    if facts["impulse_total"] > 0:
        insights.append(Insight(
            title="Спонтанные покупки",
            text=f"{money(facts['impulse_total'], cur)} ушло на сладкое, снеки, напитки и подобное. "
            "Попробуйте правило «сначала список, потом магазин».",
            saving=round(facts["impulse_total"] * 4 * 0.3),
        ))
    if facts.get("cheaper_elsewhere"):
        c = facts["cheaper_elsewhere"][0]
        insights.append(Insight(
            title="Можно дешевле",
            text=f"«{c['product']}» в {c['cheaper_store']} на {c['diff_pct']:.0f}% дешевле, чем вы обычно платите.",
            saving=c["monthly_saving"],
        ))
    if facts["wishlist_refused_this_week"] > 0:
        insights.append(Insight(
            title="Отличное решение 💪",
            text=f"Отказались от покупок на {money(facts['wishlist_refused_this_week'], cur)}.",
            saving=None,
        ))
    return WeeklyReportAI(
        headline=f"Неделя: {money(facts['total'], cur)}{trend}",
        summary=f"Чеков: {facts['receipts']}. Больше всего потратили на "
        f"«{facts['categories'][0]['name']}»." if facts["categories"] else f"Чеков: {facts['receipts']}.",
        insights=insights[:3],
        tip="Сканируйте все чеки семьи — чем полнее данные, тем точнее советы.",
    )


async def build_weekly_report(
    session: AsyncSession, household: Household, now: datetime | None = None, force: bool = False
) -> Report:
    tz = country_tz(household.country)
    start, end = last_full_week(now or datetime.now(UTC), tz)
    existing = await session.scalar(
        select(Report).where(Report.household_id == household.id, Report.kind == "weekly", Report.period_start == start)
    )
    if existing and not force:
        return existing

    facts = await collect_facts(session, household, start, end)
    used_ai = False
    if facts["receipts"] == 0:
        content = WeeklyReportAI(
            headline="На прошлой неделе чеков не было",
            summary="Сканируйте чеки — и в понедельник придёт разбор трат с советами.",
            insights=[],
            tip="Чек можно сфотографировать или отсканировать его QR-код прямо в приложении или в боте.",
        )
    else:
        try:
            content = await ai.parse(
                WeeklyReportAI,
                "Данные за неделю (JSON):\n" + json.dumps(facts, ensure_ascii=False),
                system=SYSTEM,
                model=get_settings().claude_model,
                effort="medium",
            )
            content.insights = content.insights[:3]
            used_ai = True
        except ai.AIError as e:
            log.warning("weekly report AI failed for household %s: %s", household.id, e)
            content = fallback_report(facts)

    data = {"facts": facts, "report": content.model_dump(), "title": period_title(start, end)}
    if existing:
        existing.data, existing.ai, existing.sent_at = data, used_ai, None
        report = existing
    else:
        report = Report(household_id=household.id, kind="weekly", period_start=start, period_end=end,
                        data=data, ai=used_ai)
        session.add(report)
    await session.commit()
    return report


def report_text(report: Report, currency: str) -> str:
    r = WeeklyReportAI.model_validate(report.data["report"])
    lines = [f"📅 Неделя {report.data['title']}", "", r.headline, r.summary]
    for i in r.insights:
        saving = f" (≈ {money(i.saving, currency)} в месяц)" if i.saving else ""
        lines += ["", f"• {i.title}{saving}", i.text]
    lines += ["", f"💡 {r.tip}"]
    return "\n".join(lines)
