import re

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Store
from app.schemas.extraction import ReceiptData
from app.services.geo.geocode import geocode


def _norm(s: str | None) -> str:
    return re.sub(r"[\s,.\"«»]+", " ", (s or "").lower()).strip()


async def resolve_store(
    session: AsyncSession,
    data: ReceiptData,
    http: httpx.AsyncClient,
    device_location: tuple[float, float] | None = None,
) -> Store | None:
    """Находит магазин по БИН/ИНН + адресу (или сети + адресу), иначе создаёт и геокодирует."""
    if not (data.store_name or data.tax_id or data.address):
        return None
    addr = _norm(data.address)
    q = select(Store)
    if data.tax_id:
        q = q.where(Store.tax_id == data.tax_id)
    elif data.store_chain:
        q = q.where(func.lower(Store.chain) == data.store_chain.lower())
    else:
        q = q.where(func.lower(Store.name) == (data.store_name or "").lower())
    for store in (await session.scalars(q)).all():
        if _norm(store.address) == addr:
            if store.lat is None and device_location:
                store.lat, store.lon = device_location
            return store

    store = Store(
        chain=data.store_chain,
        name=(data.store_name or data.store_chain or "Магазин")[:255],
        tax_id=data.tax_id,
        address=data.address,
        country=data.country,
    )
    coords = await geocode(data.address, data.country, http) if data.address else None
    coords = coords or device_location
    if coords:
        store.lat, store.lon = coords
    session.add(store)
    await session.flush()
    return store
