"""Бюджеты (лимиты), копилки и список желаний."""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Admin, Editor, Lang, Member, SessionDep
from app.models import (
    Budget,
    Category,
    Household,
    ReceiptItem,
    Report,
    Role,
    SavingsGoal,
    ShoppingListItem,
    WishDecision,
    WishlistItem,
)
from app.schemas.money import (
    BudgetIn,
    BudgetsOut,
    BudgetStatusOut,
    BudgetUpdate,
    ContributionIn,
    ContributionOut,
    GoalIn,
    GoalOut,
    GoalUpdate,
    LeftoverIn,
    LeftoverOut,
    ReportOut,
    ShoppingItemIn,
    ShoppingItemOut,
    ShoppingItemUpdate,
    WishDecisionIn,
    WishIn,
    WishlistOut,
    WishOut,
)
from app.services.budgets import Month, budget_statuses, month_leftover, transfer_leftover
from app.services.tz import country_tz
from app.services.goals import GoalError, contribute, decide_wish, goal_status, ready_at
from app.services.prices.compare import shopping_hints
from app.services.reports import build_weekly_report, period_title, report_content

router = APIRouter(prefix="/households/{household_id}", tags=["money"])


# ---------------- Лимиты ----------------


@router.get("/budgets", response_model=BudgetsOut)
async def list_budgets(household_id: int, member: Member, session: SessionDep, month: str | None = None):
    household = await session.get(Household, household_id)
    try:
        m = Month.parse(month) if month else Month.of(datetime.now(UTC), country_tz(household.country))
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "month в формате ГГГГ-ММ") from e
    statuses = await budget_statuses(session, household, m)
    return BudgetsOut(month=m.key, budgets=[BudgetStatusOut(**asdict(s)) for s in statuses])


@router.post("/budgets", response_model=BudgetsOut, status_code=201)
async def create_budget(household_id: int, body: BudgetIn, member: Admin, session: SessionDep):
    if body.category_id is not None and await session.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нет такой категории")
    exists = await session.scalar(
        select(Budget).where(
            Budget.household_id == household_id,
            Budget.category_id.is_(None) if body.category_id is None else Budget.category_id == body.category_id,
        )
    )
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Лимит на эту категорию уже есть — измените его")
    session.add(Budget(household_id=household_id, category_id=body.category_id,
                       monthly_limit=body.monthly_limit, created_by=member.user_id))
    try:
        await session.commit()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "Лимит на эту категорию уже есть") from e
    return await list_budgets(household_id, member, session)


async def _budget(session, household_id: int, budget_id: int) -> Budget:
    budget = await session.get(Budget, budget_id)
    if budget is None or budget.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Лимит не найден")
    return budget


@router.patch("/budgets/{budget_id}", response_model=BudgetsOut)
async def update_budget(household_id: int, budget_id: int, body: BudgetUpdate, member: Admin, session: SessionDep):
    budget = await _budget(session, household_id, budget_id)
    budget.monthly_limit = body.monthly_limit
    await session.commit()
    return await list_budgets(household_id, member, session)


@router.delete("/budgets/{budget_id}", status_code=204)
async def delete_budget(household_id: int, budget_id: int, member: Admin, session: SessionDep):
    await session.delete(await _budget(session, household_id, budget_id))
    await session.commit()


# ---------------- Копилки ----------------


def _goal_out(goal: SavingsGoal) -> GoalOut:
    st = goal_status(goal)
    recent = sorted(goal.contributions, key=lambda c: c.id, reverse=True)[:10]
    return GoalOut(
        id=goal.id, name=goal.name, emoji=goal.emoji, target_amount=goal.target_amount, deadline=goal.deadline,
        archived=goal.archived, achieved_at=goal.achieved_at, created_at=goal.created_at, **asdict(st),
        recent=[ContributionOut.model_validate(c, from_attributes=True) for c in recent],
    )


async def _goal(session, household_id: int, goal_id: int) -> SavingsGoal:
    goal = await session.get(SavingsGoal, goal_id)
    if goal is None or goal.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Копилка не найдена")
    return goal


@router.get("/goals", response_model=list[GoalOut])
async def list_goals(household_id: int, member: Member, session: SessionDep, include_archived: bool = False):
    q = select(SavingsGoal).where(SavingsGoal.household_id == household_id)
    if not include_archived:
        q = q.where(SavingsGoal.archived.is_(False))
    goals = (await session.scalars(q.order_by(SavingsGoal.id))).all()
    return [_goal_out(g) for g in goals]


@router.post("/goals", response_model=GoalOut, status_code=201)
async def create_goal(household_id: int, body: GoalIn, member: Editor, session: SessionDep):
    goal = SavingsGoal(household_id=household_id, created_by=member.user_id, contributions=[], **body.model_dump())
    session.add(goal)
    await session.commit()
    return _goal_out(await _goal(session, household_id, goal.id))


@router.patch("/goals/{goal_id}", response_model=GoalOut)
async def update_goal(household_id: int, goal_id: int, body: GoalUpdate, member: Editor, session: SessionDep):
    goal = await _goal(session, household_id, goal_id)
    for field in ("name", "emoji", "target_amount", "deadline", "archived"):
        value = getattr(body, field)
        if value is not None:
            setattr(goal, field, value)
    if body.clear_deadline:
        goal.deadline = None
    await session.commit()
    return _goal_out(goal)


@router.delete("/goals/{goal_id}", status_code=204)
async def delete_goal(household_id: int, goal_id: int, member: Admin, session: SessionDep):
    await session.delete(await _goal(session, household_id, goal_id))
    await session.commit()


@router.post("/goals/{goal_id}/contributions", response_model=GoalOut, status_code=201)
async def add_contribution(
    household_id: int, goal_id: int, body: ContributionIn, member: Editor, session: SessionDep
):
    goal = await _goal(session, household_id, goal_id)
    try:
        await contribute(session, goal, member.user_id, body.amount, note=body.note)
    except GoalError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await session.commit()
    return _goal_out(goal)


# ---------------- Список желаний ----------------


def _wish_out(w: WishlistItem) -> WishOut:
    return WishOut(
        id=w.id, user_id=w.user_id, title=w.title, price=w.price, category_id=w.category_id,
        cool_off_hours=w.cool_off_hours, created_at=w.created_at, ready_at=ready_at(w),
        decision=w.decision, decided_at=w.decided_at, goal_id=w.goal_id,
    )


@router.get("/wishlist", response_model=WishlistOut)
async def wishlist(household_id: int, member: Member, session: SessionDep):
    items = (
        await session.scalars(
            select(WishlistItem).where(WishlistItem.household_id == household_id).order_by(WishlistItem.id.desc())
        )
    ).all()
    saved = await session.scalar(
        select(func.coalesce(func.sum(WishlistItem.price), 0)).where(
            WishlistItem.household_id == household_id, WishlistItem.decision == WishDecision.refused
        )
    )
    return WishlistOut(items=[_wish_out(w) for w in items], saved_by_refusals=saved)


@router.post("/wishlist", response_model=WishOut, status_code=201)
async def add_wish(household_id: int, body: WishIn, member: Member, session: SessionDep):
    """Добавлять желания могут все, включая детей: «подумать до завтра» — полезная привычка."""
    if body.category_id is not None and await session.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нет такой категории")
    item = WishlistItem(household_id=household_id, user_id=member.user_id, **body.model_dump())
    session.add(item)
    await session.commit()
    return _wish_out(item)


async def _wish(session, household_id: int, wish_id: int) -> WishlistItem:
    item = await session.get(WishlistItem, wish_id)
    if item is None or item.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Желание не найдено")
    return item


@router.post("/wishlist/{wish_id}/decision", response_model=WishOut)
async def decide(household_id: int, wish_id: int, body: WishDecisionIn, member: Member, session: SessionDep):
    item = await _wish(session, household_id, wish_id)
    goal = await _goal(session, household_id, body.goal_id) if body.goal_id else None
    if goal is not None and member.role == Role.child:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Пополнять копилку может взрослый участник")
    try:
        await decide_wish(session, item, body.decision, member.user_id, goal, body.force)
    except GoalError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await session.commit()
    return _wish_out(item)


@router.delete("/wishlist/{wish_id}", status_code=204)
async def delete_wish(household_id: int, wish_id: int, member: Member, session: SessionDep):
    item = await _wish(session, household_id, wish_id)
    if item.user_id != member.user_id and member.role not in (Role.owner, Role.admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Удалить можно только своё желание")
    await session.delete(item)
    await session.commit()


# ---------------- Список покупок ----------------


async def _shopping_out(
    session, items: list[ShoppingListItem], hints: dict[int, str] | None = None
) -> list[ShoppingItemOut]:
    hints = hints or {}
    item_ids = [i.receipt_item_id for i in items if i.receipt_item_id]
    receipt_of = dict(
        (await session.execute(select(ReceiptItem.id, ReceiptItem.receipt_id).where(ReceiptItem.id.in_(item_ids)))).all()
    ) if item_ids else {}
    return [
        ShoppingItemOut(
            id=i.id, title=i.title, added_by=i.added_by, checked=i.checked_at is not None, checked_at=i.checked_at,
            bought_in_receipt=receipt_of.get(i.receipt_item_id), created_at=i.created_at,
            price_hint=hints.get(i.id),
        )
        for i in items
    ]


@router.get("/shopping-list", response_model=list[ShoppingItemOut])
async def shopping_list(household_id: int, member: Member, session: SessionDep):
    """Открытые позиции + вычеркнутые за последние 3 дня."""
    since = datetime.now(UTC) - timedelta(days=3)
    items = (
        await session.scalars(
            select(ShoppingListItem)
            .where(
                ShoppingListItem.household_id == household_id,
                (ShoppingListItem.checked_at.is_(None)) | (ShoppingListItem.checked_at >= since),
            )
            .order_by(ShoppingListItem.checked_at.is_not(None), ShoppingListItem.id)
        )
    ).all()
    household = await session.get(Household, household_id)
    return await _shopping_out(session, list(items), await shopping_hints(session, household))


@router.post("/shopping-list", response_model=list[ShoppingItemOut], status_code=201)
async def add_shopping(household_id: int, body: ShoppingItemIn, member: Member, session: SessionDep):
    """Добавлять могут все, включая детей. «молоко, хлеб, яйца» — три позиции."""
    titles = [t.strip()[:120] for raw in body.titles for t in raw.replace("\n", ",").split(",") if t.strip()]
    if not titles:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Пустой список")
    for t in titles:
        session.add(ShoppingListItem(household_id=household_id, title=t, added_by=member.user_id))
    await session.commit()
    return await shopping_list(household_id, member, session)


async def _shopping_item(session, household_id: int, item_id: int) -> ShoppingListItem:
    item = await session.get(ShoppingListItem, item_id)
    if item is None or item.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Позиция не найдена")
    return item


@router.patch("/shopping-list/{item_id}", response_model=list[ShoppingItemOut])
async def update_shopping(
    household_id: int, item_id: int, body: ShoppingItemUpdate, member: Member, session: SessionDep
):
    item = await _shopping_item(session, household_id, item_id)
    if body.title is not None:
        item.title = body.title.strip()
    if body.checked is not None:
        item.checked_at = datetime.now(UTC) if body.checked else None
        if not body.checked:
            item.receipt_item_id = None
    await session.commit()
    return await shopping_list(household_id, member, session)


@router.delete("/shopping-list/{item_id}", status_code=204)
async def delete_shopping(household_id: int, item_id: int, member: Member, session: SessionDep):
    await session.delete(await _shopping_item(session, household_id, item_id))
    await session.commit()


@router.post("/shopping-list/clear-checked", status_code=204)
async def clear_checked(household_id: int, member: Member, session: SessionDep):
    for item in (
        await session.scalars(
            select(ShoppingListItem).where(
                ShoppingListItem.household_id == household_id, ShoppingListItem.checked_at.is_not(None)
            )
        )
    ).all():
        await session.delete(item)
    await session.commit()


# ---------------- Остаток лимита → копилка ----------------


@router.get("/budgets/leftover", response_model=LeftoverOut)
async def get_leftover(household_id: int, member: Member, session: SessionDep, month: str | None = None):
    """Остаток лимитов за месяц (по умолчанию — прошлый)."""
    household = await session.get(Household, household_id)
    tz = country_tz(household.country)
    try:
        m = Month.parse(month) if month else Month.of(
            datetime.now(UTC).astimezone(tz).replace(day=1) - timedelta(days=1), tz
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "month в формате ГГГГ-ММ") from e
    return LeftoverOut(**asdict(await month_leftover(session, household, m)))


@router.post("/budgets/leftover", response_model=LeftoverOut)
async def post_leftover(household_id: int, body: LeftoverIn, member: Editor, session: SessionDep):
    household = await session.get(Household, household_id)
    goal = await _goal(session, household_id, body.goal_id)
    try:
        left = await transfer_leftover(session, household, Month.parse(body.month), goal, member.user_id, body.amount)
    except (GoalError, ValueError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await session.commit()
    return LeftoverOut(**asdict(left))


# ---------------- Еженедельный отчёт ----------------


def _report_out(r: Report, lang: str) -> ReportOut:
    body, used_ai = report_content(r, lang)
    return ReportOut(
        id=r.id, title=period_title(r.period_start, r.period_end, lang), period_start=r.period_start,
        period_end=r.period_end, ai=used_ai, headline=body.headline, summary=body.summary,
        insights=[i.model_dump() for i in body.insights], tip=body.tip, facts=r.data["facts"], created_at=r.created_at,
    )


@router.get("/reports", response_model=list[ReportOut])
async def list_reports(household_id: int, member: Member, session: SessionDep, lang: Lang, limit: int = 8):
    reports = (
        await session.scalars(
            select(Report).where(Report.household_id == household_id, Report.kind == "weekly")
            .order_by(Report.period_start.desc()).limit(min(limit, 52))
        )
    ).all()
    return [_report_out(r, lang) for r in reports]


@router.post("/reports/weekly", response_model=ReportOut)
async def weekly_report(
    household_id: int, member: Member, session: SessionDep, lang: Lang, regenerate: bool = False
):
    """Отчёт за прошлую неделю: создаётся один раз, повторный вызов возвращает готовый.
    regenerate=true (для владельца/админа) пересобирает его заново."""
    if regenerate and member.role not in (Role.owner, Role.admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Пересобрать отчёт может владелец или администратор")
    household = await session.get(Household, household_id)
    return _report_out(await build_weekly_report(session, household, force=regenerate, lang=lang), lang)
