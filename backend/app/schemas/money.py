from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.models import ContributionSource, WishDecision
from app.schemas.receipt import UtcDatetime


class BudgetIn(BaseModel):
    category_id: int | None = Field(default=None, description="null — лимит на все расходы")
    monthly_limit: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


class BudgetUpdate(BaseModel):
    monthly_limit: Decimal = Field(gt=0, max_digits=14, decimal_places=2)


class BudgetStatusOut(BaseModel):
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
    daily_allowance: Decimal | None


class BudgetsOut(BaseModel):
    month: str
    budgets: list[BudgetStatusOut]


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    emoji: str = Field(default="🎯", max_length=8)
    target_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    deadline: date | None = None


class GoalUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    emoji: str | None = Field(default=None, max_length=8)
    target_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    deadline: date | None = None
    clear_deadline: bool = False
    archived: bool | None = None


class ContributionIn(BaseModel):
    amount: Decimal = Field(max_digits=14, decimal_places=2, description="отрицательная — снять из копилки")
    note: str | None = Field(default=None, max_length=255)


class ContributionOut(BaseModel):
    id: int
    user_id: int | None
    amount: Decimal
    source: ContributionSource
    note: str | None
    created_at: UtcDatetime


class GoalOut(BaseModel):
    id: int
    name: str
    emoji: str
    target_amount: Decimal
    deadline: date | None
    archived: bool
    achieved_at: UtcDatetime | None
    created_at: UtcDatetime
    saved: Decimal
    remaining: Decimal
    percent: float
    monthly_needed: Decimal | None
    monthly_pace: Decimal
    eta: date | None
    on_track: bool | None
    recent: list[ContributionOut] = []


class WishIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    category_id: int | None = None
    cool_off_hours: Literal[24, 72, 168] = 24


class WishDecisionIn(BaseModel):
    decision: WishDecision
    goal_id: int | None = Field(default=None, description="куда отправить сэкономленное при отказе")
    force: bool = Field(default=False, description="купить, не дождавшись конца «остывания»")


class WishOut(BaseModel):
    id: int
    user_id: int | None
    title: str
    price: Decimal
    category_id: int | None
    cool_off_hours: int
    created_at: UtcDatetime
    ready_at: datetime
    decision: WishDecision | None
    decided_at: UtcDatetime | None
    goal_id: int | None


class WishlistOut(BaseModel):
    items: list[WishOut]
    saved_by_refusals: Decimal  # сколько сэкономлено отказами за всё время


class ShoppingItemIn(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=50, description="можно добавить сразу несколько")


class ShoppingItemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    checked: bool | None = None


class ShoppingItemOut(BaseModel):
    id: int
    title: str
    added_by: int | None
    checked: bool
    checked_at: UtcDatetime | None
    bought_in_receipt: int | None = None  # чек, в котором позиция найдена автоматически
    price_hint: str | None = None  # «дешевле в Small — 590 ₸ (вы платили ~650 ₸)»
    created_at: UtcDatetime


class LeftoverOut(BaseModel):
    month: str
    amount: Decimal
    transferred: Decimal | None
    goal_id: int | None


class LeftoverIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    goal_id: int
    amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)


class InsightOut(BaseModel):
    title: str
    text: str
    saving: float | None


class ReportOut(BaseModel):
    id: int
    title: str
    period_start: date
    period_end: date
    ai: bool
    headline: str
    summary: str
    insights: list[InsightOut]
    tip: str
    facts: dict
    created_at: UtcDatetime
