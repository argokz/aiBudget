"""Лимиты по категориям: сколько потрачено, прогноз на конец месяца, предупреждения 80% / 100%."""

import calendar
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.i18n import category_name, t
from app.models import (
    Budget,
    BudgetAlert,
    Category,
    ContributionSource,
    GoalContribution,
    Household,
    Receipt,
    ReceiptItem,
    SavingsGoal,
)
from app.services.analytics import COUNTED
from app.services.goals import GoalError, contribute
from app.services.receipts.summary import money
from app.services.tz import country_tz

THRESHOLDS = (80, 100)


@dataclass
class Month:
    year: int
    month: int

    @property
    def key(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"

    @classmethod
    def parse(cls, key: str) -> "Month":
        y, m = key.split("-")
        month = cls(int(y), int(m))
        if not 1 <= month.month <= 12:
            raise ValueError("bad month")
        return month

    @classmethod
    def of(cls, dt: datetime, tz) -> "Month":
        local = dt.astimezone(tz)
        return cls(local.year, local.month)

    @property
    def days(self) -> int:
        return calendar.monthrange(self.year, self.month)[1]

    def bounds(self, tz) -> tuple[datetime, datetime]:
        """Начало и конец месяца по местному времени семьи, в UTC."""
        start = datetime(self.year, self.month, 1, tzinfo=tz)
        end = datetime(self.year + self.month // 12, self.month % 12 + 1, 1, tzinfo=tz)
        return start.astimezone(UTC), end.astimezone(UTC)


@dataclass
class BudgetStatus:
    id: int
    category_id: int | None
    category_slug: str | None
    category_name: str
    limit: Decimal
    spent: Decimal
    remaining: Decimal
    percent: float
    level: Literal["ok", "warning", "over"]
    forecast: Decimal
    forecast_over: bool
    daily_allowance: Decimal | None  # сколько можно тратить в день до конца месяца


def _q(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def spent_by_category(
    session: AsyncSession, household_id: int, start: datetime, end: datetime
) -> dict[int | None, Decimal]:
    rows = await session.execute(
        select(ReceiptItem.category_id, func.sum(ReceiptItem.total))
        .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
        .where(
            Receipt.household_id == household_id,
            Receipt.status.in_(COUNTED),
            Receipt.purchased_at >= start,
            Receipt.purchased_at < end,
        )
        .group_by(ReceiptItem.category_id)
    )
    return {cid: Decimal(amount) for cid, amount in rows.all()}


def _subtree(category: Category, categories: list[Category]) -> set[int]:
    ids = {category.id}
    changed = True
    while changed:
        changed = False
        for c in categories:
            if c.parent_id in ids and c.id not in ids:
                ids.add(c.id)
                changed = True
    return ids


async def budget_statuses(
    session: AsyncSession, household: Household, month: Month | None = None, now: datetime | None = None
) -> list[BudgetStatus]:
    tz = country_tz(household.country)
    now = now or datetime.now(UTC)
    month = month or Month.of(now, tz)
    start, end = month.bounds(tz)

    budgets = (
        await session.scalars(select(Budget).where(Budget.household_id == household.id).order_by(Budget.id))
    ).all()
    if not budgets:
        return []
    categories = (await session.scalars(select(Category))).all()
    spent_map = await spent_by_category(session, household.id, start, end)
    total_spent = sum(spent_map.values(), Decimal(0))

    is_current = start <= now < end
    elapsed_days = (now.astimezone(tz).day if is_current else month.days)
    days_left = month.days - elapsed_days + 1 if is_current else 0

    result = []
    for b in budgets:
        if b.category is None:
            spent = total_spent
            name, slug = "Все расходы", None
        else:
            ids = _subtree(b.category, categories)
            spent = sum((v for k, v in spent_map.items() if k in ids), Decimal(0))
            name, slug = b.category.name_ru, b.category.slug
        limit = Decimal(b.monthly_limit)
        percent = float(spent / limit * 100) if limit else 0.0
        forecast = _q(spent / elapsed_days * month.days) if is_current and elapsed_days else _q(spent)
        remaining = _q(limit - spent)
        result.append(
            BudgetStatus(
                id=b.id,
                category_id=b.category_id,
                category_slug=slug,
                category_name=name,
                limit=_q(limit),
                spent=_q(spent),
                remaining=remaining,
                percent=round(percent, 1),
                level="over" if percent >= 100 else "warning" if percent >= 80 else "ok",
                forecast=forecast,
                forecast_over=forecast > limit,
                daily_allowance=_q(max(remaining, Decimal(0)) / days_left) if days_left else None,
            )
        )
    return result


@dataclass
class BudgetAlertNote:
    """Новое предупреждение о лимите; текст — на языке получателя."""

    status: BudgetStatus
    exhausted: bool
    currency: str

    def text(self, lang: str | None = "ru") -> str:
        st, cur = self.status, self.currency
        name = category_name(st.category_slug, lang, "Все расходы")
        if self.exhausted:
            return t(lang, "🔴 Лимит «{0}» исчерпан: {1} из {2} ({3}%).", name, money(st.spent, cur),
                     money(st.limit, cur), f"{st.percent:.0f}")
        tail = t(lang, " Осталось ~{0} в день.", money(st.daily_allowance, cur)) if st.daily_allowance is not None else ""
        return t(lang, "🟡 «{0}»: потрачено {1}% лимита ({2} из {3}).", name, f"{st.percent:.0f}",
                 money(st.spent, cur), money(st.limit, cur)) + tail


async def check_budget_alerts(
    session: AsyncSession, household: Household, at: datetime | None
) -> list[BudgetAlertNote]:
    """Новые предупреждения о лимитах за месяц покупки. Каждый порог — один раз за месяц."""
    if at is None:
        return []
    tz = country_tz(household.country)
    month = Month.of(at if at.tzinfo else at.replace(tzinfo=UTC), tz)
    messages = []
    for st in await budget_statuses(session, household, month):
        crossed = [t for t in THRESHOLDS if st.percent >= t]
        if not crossed:
            continue
        sent = set(
            (
                await session.scalars(
                    select(BudgetAlert.threshold).where(
                        BudgetAlert.budget_id == st.id, BudgetAlert.period == month.key
                    )
                )
            ).all()
        )
        new = [t for t in crossed if t not in sent]
        if not new:
            continue
        for t in new:
            session.add(BudgetAlert(budget_id=st.id, period=month.key, threshold=t))
        messages.append(BudgetAlertNote(st, max(new) >= 100, household.currency))
    try:
        await session.commit()
    except IntegrityError:  # параллельная обработка уже записала это предупреждение
        await session.rollback()
        return []
    return messages


# ---------------- Остаток лимита → копилка ----------------

MONTHS_RU = ["январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре", "октябре",
             "ноябре", "декабре"]


@dataclass
class Leftover:
    month: str
    amount: Decimal  # сколько осталось от лимитов (0 — не уложились или лимитов нет)
    transferred: Decimal | None  # уже отправлено в копилку
    goal_id: int | None


async def month_leftover(session: AsyncSession, household: Household, month: Month) -> Leftover:
    """Остаток за месяц: по общему лимиту, а если его нет — по лимитам верхних категорий."""
    statuses = await budget_statuses(session, household, month)
    total = next((s for s in statuses if s.category_id is None), None)
    if total is not None:
        amount = max(total.remaining, Decimal(0))
    else:
        budgeted = {s.category_id for s in statuses}
        categories = {c.id: c for c in (await session.scalars(select(Category))).all()}

        def has_budgeted_ancestor(cid: int) -> bool:
            parent = categories[cid].parent_id
            while parent is not None:
                if parent in budgeted:
                    return True
                parent = categories[parent].parent_id
            return False

        amount = sum(
            (max(s.remaining, Decimal(0)) for s in statuses if not has_budgeted_ancestor(s.category_id)), Decimal(0)
        )
    done = (
        await session.execute(
            select(GoalContribution.amount, GoalContribution.goal_id)
            .join(SavingsGoal, SavingsGoal.id == GoalContribution.goal_id)
            .where(
                SavingsGoal.household_id == household.id,
                GoalContribution.source == ContributionSource.leftover,
                GoalContribution.period == month.key,
            )
        )
    ).first()
    return Leftover(
        month=month.key,
        amount=_q(amount),
        transferred=_q(Decimal(done[0])) if done else None,
        goal_id=done[1] if done else None,
    )


async def transfer_leftover(
    session: AsyncSession,
    household: Household,
    month: Month,
    goal: SavingsGoal,
    user_id: int,
    amount: Decimal | None = None,
    now: datetime | None = None,
) -> Leftover:
    tz = country_tz(household.country)
    current = Month.of(now or datetime.now(UTC), tz)
    if (month.year, month.month) >= (current.year, current.month):
        raise GoalError("Остаток можно перевести, когда месяц закончится")
    left = await month_leftover(session, household, month)
    if left.transferred is not None:
        raise GoalError("Остаток за этот месяц уже отправлен в копилку")
    amount = _q(Decimal(amount)) if amount is not None else left.amount
    if amount <= 0 or amount > left.amount:
        raise GoalError(f"Можно перевести до {money(left.amount, household.currency)}")
    await contribute(
        session, goal, user_id, amount, ContributionSource.leftover,
        note=f"Остаток лимита в {MONTHS_RU[month.month - 1]}", period=month.key,
    )
    await session.flush()
    return Leftover(month=month.key, amount=left.amount, transferred=amount, goal_id=goal.id)
