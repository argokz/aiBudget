"""Наблюдения цен и сравнение цен одного товара в разных магазинах (краудсорсинг, анонимно)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PriceObservation, Receipt, Store
from app.services.geo.geocode import haversine_km


async def record_observations(session: AsyncSession, receipt: Receipt) -> None:
    if receipt.store_id is None:
        return
    observed = receipt.purchased_at or datetime.now(UTC)
    for item in receipt.items:
        if item.product_id is None or not item.quantity:
            continue
        unit_price = item.unit_price or (item.total / item.quantity)
        if unit_price <= 0:
            continue
        session.add(
            PriceObservation(
                product_id=item.product_id,
                store_id=receipt.store_id,
                household_id=receipt.household_id,
                receipt_item_id=item.id,
                unit_price=Decimal(unit_price).quantize(Decimal("0.01")),
                currency=receipt.currency,
                observed_at=observed,
            )
        )
    await session.flush()


@dataclass
class StorePrice:
    store_id: int
    store_name: str
    address: str | None
    lat: float | None
    lon: float | None
    min_price: Decimal
    avg_price: Decimal
    last_seen: datetime
    distance_km: float | None = None


async def compare_prices(
    session: AsyncSession,
    product_id: int,
    currency: str,
    near: tuple[float, float] | None = None,
    radius_km: float | None = None,
) -> list[StorePrice]:
    """Цены товара по магазинам. Показываем только магазины, где цену видели ≥ K разных хозяйств."""
    s = get_settings()
    since = datetime.now(UTC) - timedelta(days=s.price_compare_max_age_days)
    rows = await session.execute(
        select(
            Store.id, func.coalesce(Store.chain, Store.name), Store.address, Store.lat, Store.lon,
            func.min(PriceObservation.unit_price), func.avg(PriceObservation.unit_price),
            func.max(PriceObservation.observed_at),
        )
        .join(Store, Store.id == PriceObservation.store_id)
        .where(
            PriceObservation.product_id == product_id,
            PriceObservation.currency == currency,
            PriceObservation.observed_at >= since,
        )
        .group_by(Store.id, Store.chain, Store.name, Store.address, Store.lat, Store.lon)
        .having(func.count(func.distinct(PriceObservation.household_id)) >= s.price_compare_min_households)
    )
    result = []
    for sid, name, addr, lat, lon, mn, avg, last in rows.all():
        sp = StorePrice(sid, name, addr, lat, lon, Decimal(mn), Decimal(avg).quantize(Decimal("0.01")), last)
        if near and lat is not None:
            sp.distance_km = round(haversine_km(near[0], near[1], lat, lon), 2)
            if radius_km and sp.distance_km > radius_km:
                continue
        result.append(sp)
    return sorted(result, key=lambda x: x.min_price)
