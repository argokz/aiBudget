import re

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Receipt, Store
from app.schemas.extraction import ReceiptData
from app.services.geo.geocode import geocode


def _norm(s: str | None) -> str:
    return re.sub(r"[\s,.\"«»]+", " ", (s or "").lower()).strip()


# Крупные города региона — их название в адресе часто пишут без «г.»
CITIES = (
    "алматы", "астана", "шымкент", "караганда", "қарағанды", "актобе", "тараз", "павлодар", "усть-каменогорск",
    "семей", "атырау", "костанай", "кызылорда", "уральск", "петропавловск", "актау", "темиртау", "туркестан",
    "кокшетау", "талдыкорган", "экибастуз", "жезказган", "балхаш", "ташкент", "бишкек",
)
_CITY_MARK = re.compile(r"(^|[\s,])(г\.|город\s|қ\.|қаласы\b)", re.I)
_CITY_NAME = re.compile(r"(?:^|[\s,])(?:г\.|город)\s*([A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі\- ]+?)\s*(?:,|$)")


def has_city(address: str | None) -> bool:
    a = (address or "").lower()
    return bool(_CITY_MARK.search(a)) or any(c in a for c in CITIES)


def city_of(address: str | None) -> str | None:
    """«г.Караганда, пр. Бухар Жырау, д. 56» → «Караганда»."""
    m = _CITY_NAME.search(address or "")
    if m:
        return m.group(1).strip()
    a = (address or "").lower()
    return next((c.title() for c in CITIES if c in a), None)


async def household_city(session: AsyncSession, household_id: int) -> str | None:
    """Город, где семья обычно покупает: по адресам магазинов из её последних чеков."""
    rows = (
        await session.scalars(
            select(Store.address).join(Receipt, Receipt.store_id == Store.id)
            .where(Receipt.household_id == household_id, Store.address.is_not(None))
            .order_by(Receipt.created_at.desc()).limit(30)
        )
    ).all()
    cities = [c for c in map(city_of, rows) if c]
    return max(set(cities), key=cities.count) if cities else None


async def resolve_store(
    session: AsyncSession,
    data: ReceiptData,
    http: httpx.AsyncClient,
    device_location: tuple[float, float] | None = None,
    city_hint: str | None = None,
) -> Store | None:
    """Находит магазин по БИН/ИНН + адресу (или сети + адресу), иначе создаёт и геокодирует.

    Адрес без города («Бульвар Мира 11» на чеке кафе) есть во многих городах: тогда точнее геолокация
    телефона, а без неё — город, где семья обычно покупает (city_hint).
    """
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
    coords = None
    if data.address and has_city(data.address):
        coords = await geocode(data.address, data.country, http)
    elif data.address and not device_location and city_hint:
        coords = await geocode(f"{data.address}, {city_hint}", data.country, http)
    coords = coords or device_location
    if coords:
        store.lat, store.lon = coords
    session.add(store)
    await session.flush()
    return store
