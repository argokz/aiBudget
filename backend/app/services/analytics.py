"""Аналитика расходов и питания по хозяйству за период."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, Household, Product, Receipt, ReceiptItem, ReceiptStatus, Store, User
from app.services.tz import as_utc, country_tz

COUNTED = (ReceiptStatus.done, ReceiptStatus.needs_review)


class Amount(BaseModel):
    key: str | int | None
    name: str
    amount: Decimal
    share: float


class Nutrition(BaseModel):
    kcal: float = 0
    protein_g: float = 0
    fat_g: float = 0
    carbs_g: float = 0
    sugar_g: float = 0
    unhealthy_amount: Decimal = Decimal(0)  # траты на товары с health_score ≤ 2


class Summary(BaseModel):
    total: Decimal
    receipts: int
    avg_receipt: Decimal
    impulse_total: Decimal
    unplanned_total: Decimal  # куплено не по списку (когда семья ведёт список)
    by_category: list[Amount]  # верхний уровень
    by_subcategory: list[Amount]
    by_member: list[Amount]
    by_store: list[Amount]
    nutrition: Nutrition


class Point(BaseModel):
    period: str
    amount: Decimal


def _base(household_id: int, start: datetime, end: datetime):
    start, end = as_utc(start), as_utc(end)  # единая шкала UTC (SQLite хранит время без пояса)
    return (
        Receipt.household_id == household_id,
        Receipt.status.in_(COUNTED),
        Receipt.purchased_at >= start,
        Receipt.purchased_at < end,
    )


def _amounts(rows, total: Decimal) -> list[Amount]:
    out = [
        Amount(key=k, name=n or "—", amount=Decimal(a), share=float(Decimal(a) / total) if total else 0.0)
        for k, n, a in rows
    ]
    return sorted(out, key=lambda x: -x.amount)


def item_grams(quantity: Decimal, unit: str, net_weight_g: float | None) -> float:
    if unit in ("kg", "l"):
        return float(quantity) * 1000
    return float(quantity) * (net_weight_g or 0)


async def summary(session: AsyncSession, household_id: int, start: datetime, end: datetime) -> Summary:
    where = _base(household_id, start, end)
    total, count = (
        await session.execute(select(func.coalesce(func.sum(Receipt.total), 0), func.count(Receipt.id)).where(*where))
    ).one()
    total = Decimal(total)

    cats = {c.id: c for c in (await session.scalars(select(Category))).all()}
    sub_rows = (
        await session.execute(
            select(ReceiptItem.category_id, func.sum(ReceiptItem.total))
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(*where)
            .group_by(ReceiptItem.category_id)
        )
    ).all()
    items_total = sum((Decimal(a) for _, a in sub_rows), Decimal(0))
    top: dict[int | None, Decimal] = defaultdict(Decimal)
    sub = []
    for cid, amount in sub_rows:
        cat = cats.get(cid)
        sub.append((cat.slug if cat else None, cat.name_ru if cat else "Без категории", amount))
        root = cats.get(cat.parent_id) if cat and cat.parent_id else cat
        top[root.id if root else None] += Decimal(amount)
    by_category = _amounts(
        [(cats[k].slug if k else None, cats[k].name_ru if k else "Без категории", a) for k, a in top.items()],
        items_total,
    )

    member_rows = (
        await session.execute(
            select(Receipt.user_id, User.name, func.sum(Receipt.total))
            .outerjoin(User, User.id == Receipt.user_id)
            .where(*where)
            .group_by(Receipt.user_id, User.name)
        )
    ).all()
    store_rows = (
        await session.execute(
            select(Receipt.store_id, Store.name, func.sum(Receipt.total))
            .outerjoin(Store, Store.id == Receipt.store_id)
            .where(*where)
            .group_by(Receipt.store_id, Store.name)
        )
    ).all()

    impulse = (
        await session.scalar(
            select(func.coalesce(func.sum(ReceiptItem.total), 0))
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(*where, ReceiptItem.is_impulse.is_(True))
        )
    ) or 0

    unplanned = (
        await session.scalar(
            select(func.coalesce(func.sum(ReceiptItem.total), 0))
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(*where, ReceiptItem.planned.is_(False))
        )
    ) or 0

    nutrition = Nutrition()
    food_rows = (
        await session.execute(
            select(ReceiptItem.quantity, ReceiptItem.unit, ReceiptItem.total, Product)
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .join(Product, Product.id == ReceiptItem.product_id)
            .where(*where, Product.is_food.is_(True))
        )
    ).all()
    for qty, unit, item_total, p in food_rows:
        grams = item_grams(qty, unit, p.net_weight_g)
        nutrition.kcal += grams * (p.kcal_100g or 0) / 100
        nutrition.protein_g += grams * (p.protein_100g or 0) / 100
        nutrition.fat_g += grams * (p.fat_100g or 0) / 100
        nutrition.carbs_g += grams * (p.carbs_100g or 0) / 100
        nutrition.sugar_g += grams * (p.sugar_100g or 0) / 100
        if p.health_score is not None and p.health_score <= 2:
            nutrition.unhealthy_amount += Decimal(item_total)
    for f in ("kcal", "protein_g", "fat_g", "carbs_g", "sugar_g"):
        setattr(nutrition, f, round(getattr(nutrition, f), 1))

    return Summary(
        total=total,
        receipts=count,
        avg_receipt=(total / count).quantize(Decimal("0.01")) if count else Decimal(0),
        impulse_total=Decimal(impulse),
        unplanned_total=Decimal(unplanned),
        by_category=by_category,
        by_subcategory=_amounts(sub, items_total),
        by_member=_amounts(member_rows, total),
        by_store=_amounts(store_rows, total),
        nutrition=nutrition,
    )


async def timeseries(
    session: AsyncSession, household_id: int, start: datetime, end: datetime,
    granularity: Literal["day", "week", "month"] = "day", category_slug: str | None = None,
) -> list[Point]:
    q = select(Receipt.purchased_at, func.sum(ReceiptItem.total)).join(
        ReceiptItem, ReceiptItem.receipt_id == Receipt.id
    ).where(*_base(household_id, start, end))
    if category_slug:
        cats = (await session.scalars(select(Category))).all()
        ids = {c.id for c in cats if c.slug == category_slug or c.slug.startswith(category_slug + ".")}
        q = q.where(ReceiptItem.category_id.in_(ids))
    rows = (await session.execute(q.group_by(Receipt.id, Receipt.purchased_at))).all()
    household = await session.get(Household, household_id)
    tz = country_tz(household.country if household else None)
    buckets: dict[str, Decimal] = defaultdict(Decimal)
    for dt, amount in rows:
        dt = as_utc(dt).astimezone(tz)  # день покупки — по местному времени семьи
        if granularity == "month":
            key = dt.strftime("%Y-%m")
        elif granularity == "week":
            y, w, _ = dt.isocalendar()
            key = f"{y}-W{w:02d}"
        else:
            key = dt.strftime("%Y-%m-%d")
        buckets[key] += Decimal(amount)
    return [Point(period=k, amount=v) for k, v in sorted(buckets.items())]
