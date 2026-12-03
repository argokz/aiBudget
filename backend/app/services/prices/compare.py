"""Где дешевле: цены одного и того же товара в разных магазинах.

Два источника:
- «ваши» — где семья сама покупала этот товар (работает сразу, даже если пользователей мало);
- «сообщество» — анонимные цены других семей, только если магазин подтверждён ≥ K разными семьями.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Household, PriceObservation, Product, Receipt, ReceiptItem, Store
from app.services.analytics import COUNTED
from app.services.geo.geocode import haversine_km
from app.services.prices.observations import compare_prices
from app.services.receipts.summary import money
from app.services.shopping import matches, open_items

OWN_WINDOW_DAYS = 90
MIN_DIFF = Decimal("0.03")  # разница меньше 3% — не повод ехать в другой магазин


def _q(x: Decimal) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class StoreOffer:
    store_id: int
    store_name: str
    address: str | None
    lat: float | None
    lon: float | None
    price: Decimal  # средняя цена за единицу (шт / кг / л)
    last_seen: datetime
    source: Literal["mine", "community"]
    observations: int
    distance_km: float | None = None


async def product_offers(
    session: AsyncSession,
    household: Household,
    product_id: int,
    near: tuple[float, float] | None = None,
    radius_km: float | None = None,
) -> list[StoreOffer]:
    since = datetime.now(UTC) - timedelta(days=OWN_WINDOW_DAYS)
    own_rows = (
        await session.execute(
            select(
                Store.id, func.coalesce(Store.chain, Store.name), Store.address, Store.lat, Store.lon,
                func.avg(PriceObservation.unit_price), func.max(PriceObservation.observed_at),
                func.count(PriceObservation.id),
            )
            .join(Store, Store.id == PriceObservation.store_id)
            .where(
                PriceObservation.product_id == product_id,
                PriceObservation.household_id == household.id,
                PriceObservation.currency == household.currency,
                PriceObservation.observed_at >= since,
            )
            .group_by(Store.id, Store.chain, Store.name, Store.address, Store.lat, Store.lon)
        )
    ).all()
    offers = {
        sid: StoreOffer(sid, name, addr, lat, lon, _q(avg), last, "mine", count)
        for sid, name, addr, lat, lon, avg, last, count in own_rows
    }
    for s in await compare_prices(session, product_id, household.currency, near, radius_km):
        if s.store_id not in offers:  # свои покупки точнее для этой семьи
            offers[s.store_id] = StoreOffer(
                s.store_id, s.store_name, s.address, s.lat, s.lon, s.avg_price, s.last_seen, "community", 0,
                s.distance_km,
            )
    result = list(offers.values())
    if near:
        for o in result:
            if o.distance_km is None and o.lat is not None and o.lon is not None:
                o.distance_km = round(haversine_km(near[0], near[1], o.lat, o.lon), 2)
    return sorted(result, key=lambda o: o.price)


@dataclass
class Saving:
    product_id: int
    product_name: str
    unit: str
    paid_avg: Decimal  # сколько семья в среднем платит за единицу
    best: StoreOffer
    diff_pct: float
    monthly_qty: float
    monthly_saving: Decimal


async def savings_opportunities(
    session: AsyncSession,
    household: Household,
    near: tuple[float, float] | None = None,
    radius_km: float | None = None,
    days: int = 60,
    limit: int = 10,
) -> list[Saving]:
    """Часто покупаемые товары, которые где-то заметно дешевле. Сортировка — по экономии в месяц."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await session.execute(
            select(Product.id, Product.name, func.max(ReceiptItem.unit), func.sum(ReceiptItem.total),
                   func.sum(ReceiptItem.quantity))
            .join(ReceiptItem, ReceiptItem.product_id == Product.id)
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(
                Receipt.household_id == household.id,
                Receipt.status.in_(COUNTED),
                Receipt.currency == household.currency,
                Receipt.purchased_at >= since,
            )
            .group_by(Product.id, Product.name)
            .order_by(func.sum(ReceiptItem.total).desc())
            .limit(30)
        )
    ).all()
    result = []
    for pid, name, unit, spent, qty in rows:
        if not qty:
            continue
        paid_avg = _q(Decimal(spent) / Decimal(qty))
        offers = await product_offers(session, household, pid, near, radius_km)
        if len(offers) < 2:
            continue
        best = offers[0]
        if best.price >= paid_avg * (1 - MIN_DIFF):
            continue
        monthly_qty = float(qty) * 30 / days
        saving = _q((paid_avg - best.price) * Decimal(str(monthly_qty)))
        if saving <= 0:
            continue
        result.append(Saving(
            pid, name, unit, paid_avg, best, round(float((paid_avg - best.price) / paid_avg * 100), 1),
            round(monthly_qty, 2), saving,
        ))
    return sorted(result, key=lambda s: s.monthly_saving, reverse=True)[:limit]


def _unit_label(unit: str) -> str:
    return {"kg": "кг", "l": "л"}.get(unit, "шт")


async def shopping_hints(session: AsyncSession, household: Household) -> dict[int, str]:
    """Подсказки к списку покупок: «дешевле всего в Small — 590 ₸ (вы платили ~650 ₸)»."""
    items = await open_items(session, household.id)
    if not items:
        return {}
    since = datetime.now(UTC) - timedelta(days=OWN_WINDOW_DAYS)
    bought = (
        await session.execute(
            select(Product.id, Product.name, Product.generic_name, func.max(ReceiptItem.unit),
                   func.sum(ReceiptItem.total), func.sum(ReceiptItem.quantity))
            .join(ReceiptItem, ReceiptItem.product_id == Product.id)
            .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
            .where(Receipt.household_id == household.id, Receipt.status.in_(COUNTED),
                   Receipt.purchased_at >= since)
            .group_by(Product.id, Product.name, Product.generic_name)
            .order_by(func.sum(ReceiptItem.quantity).desc())
        )
    ).all()
    hints: dict[int, str] = {}
    for item in items:
        product = next((b for b in bought if matches(item.title, [b.generic_name, b.name])), None)
        if product is None or not product[5]:
            continue
        pid, _, _, unit, spent, qty = product
        offers = await product_offers(session, household, pid)
        if len(offers) < 2:
            continue
        paid = _q(Decimal(spent) / Decimal(qty))
        best = offers[0]
        if best.price < paid * (1 - MIN_DIFF):
            per = "" if unit == "pcs" else f"/{_unit_label(unit)}"
            whole = Decimal(1)
            hints[item.id] = (
                f"дешевле в {best.store_name} — {money(best.price.quantize(whole), household.currency)}{per} "
                f"(вы платили ~{money(paid.quantize(whole), household.currency)})"
            )
    return hints

