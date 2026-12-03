"""Копилки: прогресс, сколько откладывать в месяц, когда цель будет достигнута; список желаний."""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ContributionSource, GoalContribution, SavingsGoal, WishDecision, WishlistItem
from app.services.tz import as_utc

PACE_WINDOW_DAYS = 90


class GoalError(ValueError):
    pass


@dataclass
class GoalStatus:
    saved: Decimal
    remaining: Decimal
    percent: float
    monthly_needed: Decimal | None  # чтобы успеть к дедлайну
    monthly_pace: Decimal  # средний темп пополнений за последние 90 дней, в месяц
    eta: date | None  # когда накопится при текущем темпе
    on_track: bool | None  # успеваем ли к дедлайну


def months_between(start: date, end: date) -> int:
    """Сколько месячных взносов осталось сделать (минимум 1)."""
    months = (end.year - start.year) * 12 + (end.month - start.month) + (1 if end.day >= start.day else 0)
    return max(months, 1)


def goal_status(goal: SavingsGoal, today: date | None = None, now: datetime | None = None) -> GoalStatus:
    now = now or datetime.now(UTC)
    today = today or now.date()
    target = Decimal(goal.target_amount)
    saved = sum((Decimal(c.amount) for c in goal.contributions), Decimal(0))
    remaining = max(target - saved, Decimal(0))

    since = now - timedelta(days=PACE_WINDOW_DAYS)
    recent = [c for c in goal.contributions if as_utc(c.created_at) >= since]
    window_days = min(PACE_WINDOW_DAYS, max((now - as_utc(goal.created_at)).days, 30))
    pace = sum((Decimal(c.amount) for c in recent), Decimal(0)) / Decimal(window_days) * 30
    pace = max(pace, Decimal(0)).quantize(Decimal("0.01"))

    eta = None
    if remaining == 0:
        eta = today
    elif pace > 0:
        eta = today + timedelta(days=math.ceil(float(remaining / pace) * 30))

    monthly_needed = None
    on_track = None
    if goal.deadline and remaining > 0:
        monthly_needed = (remaining / months_between(today, goal.deadline)).quantize(Decimal("1"), ROUND_UP)
        on_track = eta is not None and eta <= goal.deadline
    elif goal.deadline:
        on_track = True

    return GoalStatus(
        saved=saved.quantize(Decimal("0.01")),
        remaining=remaining.quantize(Decimal("0.01")),
        percent=round(float(saved / target * 100), 1) if target else 0.0,
        monthly_needed=monthly_needed,
        monthly_pace=pace,
        eta=eta,
        on_track=on_track,
    )


async def contribute(
    session: AsyncSession,
    goal: SavingsGoal,
    user_id: int | None,
    amount: Decimal,
    source: ContributionSource = ContributionSource.manual,
    note: str | None = None,
    period: str | None = None,
) -> GoalContribution:
    amount = Decimal(amount).quantize(Decimal("0.01"))
    if amount == 0:
        raise GoalError("Сумма не может быть нулевой")
    saved = sum((Decimal(c.amount) for c in goal.contributions), Decimal(0))
    if saved + amount < 0:
        raise GoalError(f"В копилке только {saved} — столько снять нельзя")
    contribution = GoalContribution(
        goal=goal, user_id=user_id, amount=amount, source=source, note=note, period=period
    )
    session.add(contribution)
    await session.flush()
    if saved + amount >= Decimal(goal.target_amount):
        goal.achieved_at = goal.achieved_at or datetime.now(UTC)
    else:
        goal.achieved_at = None
    return contribution


# ---------------- Список желаний ----------------


def ready_at(item: WishlistItem) -> datetime:
    return as_utc(item.created_at) + timedelta(hours=item.cool_off_hours)


async def decide_wish(
    session: AsyncSession,
    item: WishlistItem,
    decision: WishDecision,
    user_id: int,
    goal: SavingsGoal | None = None,
    force: bool = False,
) -> WishlistItem:
    if item.decision is not None:
        raise GoalError("Решение по этому желанию уже принято")
    now = datetime.now(UTC)
    if decision == WishDecision.bought and not force and now < ready_at(item):
        hours = math.ceil((ready_at(item) - now).total_seconds() / 3600)
        raise GoalError(f"Подождите ещё {hours} ч — если желание не пройдёт, покупка того стоит")
    item.decision = decision
    item.decided_at = now
    if decision == WishDecision.refused and goal is not None:
        await contribute(
            session, goal, user_id, Decimal(item.price), ContributionSource.wishlist, note=f"Отказ: {item.title}"
        )
        item.goal_id = goal.id
    await session.flush()
    return item
