from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import Member, SessionDep
from app.models import Category, Household, PriceObservation, Product, Store
from app.schemas.receipt import CategoryOut, ProductOut
from app.services import analytics
from app.services.prices.observations import compare_prices

router = APIRouter(tags=["analytics"])


def _period(date_from: datetime | None, date_to: datetime | None) -> tuple[datetime, datetime]:
    end = date_to or datetime.now(UTC) + timedelta(days=1)
    start = date_from or end - timedelta(days=31)
    if start >= end:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "date_from должна быть раньше date_to")
    return start, end


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(session: SessionDep):
    return (await session.scalars(select(Category).order_by(Category.id))).all()


@router.get("/households/{household_id}/analytics/summary", response_model=analytics.Summary)
async def summary(
    household_id: int, member: Member, session: SessionDep,
    date_from: datetime | None = None, date_to: datetime | None = None,
):
    return await analytics.summary(session, household_id, *_period(date_from, date_to))


@router.get("/households/{household_id}/analytics/timeseries", response_model=list[analytics.Point])
async def timeseries(
    household_id: int, member: Member, session: SessionDep,
    date_from: datetime | None = None, date_to: datetime | None = None,
    granularity: Literal["day", "week", "month"] = "day", category: str | None = None,
):
    return await analytics.timeseries(session, household_id, *_period(date_from, date_to), granularity, category)


class PricePoint(BaseModel):
    observed_at: datetime
    unit_price: Decimal
    store_name: str


class StorePriceOut(BaseModel):
    store_id: int
    store_name: str
    address: str | None
    lat: float | None
    lon: float | None
    min_price: Decimal
    avg_price: Decimal
    last_seen: datetime
    distance_km: float | None


class ProductPricesOut(BaseModel):
    product: ProductOut
    my_history: list[PricePoint]
    stores: list[StorePriceOut]


@router.get("/households/{household_id}/products/{product_id}/prices", response_model=ProductPricesOut)
async def product_prices(
    household_id: int, product_id: int, member: Member, session: SessionDep,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    radius_km: Annotated[float | None, Query(gt=0, le=100)] = None,
):
    product = await session.get(Product, product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Товар не найден")
    household = await session.get(Household, household_id)
    rows = (
        await session.execute(
            select(PriceObservation.observed_at, PriceObservation.unit_price, Store.name)
            .join(Store, Store.id == PriceObservation.store_id)
            .where(PriceObservation.product_id == product_id, PriceObservation.household_id == household_id)
            .order_by(PriceObservation.observed_at)
        )
    ).all()
    near = (lat, lon) if lat is not None and lon is not None else None
    stores = await compare_prices(session, product_id, household.currency, near, radius_km)
    return ProductPricesOut(
        product=ProductOut.model_validate(product),
        my_history=[PricePoint(observed_at=o, unit_price=p, store_name=n) for o, p, n in rows],
        stores=[StorePriceOut(**s.__dict__) for s in stores],
    )
