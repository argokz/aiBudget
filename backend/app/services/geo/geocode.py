"""Геокодирование адреса магазина. Провайдер выбирается настройкой GEOCODER."""

import asyncio
import logging
import math

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

COUNTRY_NAMES = {"KZ": "Казахстан", "UZ": "Узбекистан", "RU": "Россия", "KG": "Кыргызстан"}
_nominatim_lock = asyncio.Lock()  # политика Nominatim: не чаще 1 запроса в секунду


async def geocode(address: str, country: str | None, http: httpx.AsyncClient) -> tuple[float, float] | None:
    s = get_settings()
    query = address if not country or COUNTRY_NAMES.get(country, "") in address else \
        f"{address}, {COUNTRY_NAMES.get(country, country)}"
    try:
        if s.geocoder == "2gis" and s.twogis_api_key:
            resp = await http.get(
                "https://catalog.api.2gis.com/3.0/items/geocode",
                params={"q": query, "fields": "items.point", "key": s.twogis_api_key},
                timeout=10,
            )
            items = resp.json().get("result", {}).get("items", [])
            if items and "point" in items[0]:
                return items[0]["point"]["lat"], items[0]["point"]["lon"]
            return None
        if s.geocoder == "nominatim":
            async with _nominatim_lock:
                params = {"q": query, "format": "json", "limit": 1}
                if country:
                    params["countrycodes"] = country.lower()
                resp = await http.get(
                    "https://nominatim.openstreetmap.org/search",
                    params=params,
                    headers={"User-Agent": s.geocoder_user_agent},
                    timeout=10,
                )
                await asyncio.sleep(1)
            rows = resp.json() if resp.status_code == 200 else []
            if rows:
                return float(rows[0]["lat"]), float(rows[0]["lon"])
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("geocode failed for %r: %s", address, e)
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
