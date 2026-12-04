"""Open Food Facts — открытая база продуктов: точные КБЖУ и вес по штрихкоду (EAN/GTIN).

Используется при создании нового товара: если штрихкод известен базе, её данные заменяют оценку ИИ.
Уходит только штрихкод товара — никаких данных пользователя.
"""

import logging
import re
from dataclasses import dataclass, field

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

API = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
FIELDS = "code,product_name,product_name_ru,product_name_kk,brands,quantity,nutriments,nutriscore_grade,nova_group"
USER_AGENT = "aiBudget/0.1 (+https://github.com/argokz/aiBudget)"
NUTRISCORE_TO_HEALTH = {"a": 5, "b": 4, "c": 3, "d": 2, "e": 1}


def valid_gtin(code: str | None) -> bool:
    """EAN-8/UPC-A/EAN-13/GTIN-14 с верной контрольной цифрой (внутренние коды магазинов отсекаются)."""
    if not code or not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return False
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


_QTY = re.compile(r"(\d+(?:[.,]\d+)?)\s*(кг|kg|гр|г|g|мл|ml|л|l)\b", re.IGNORECASE)


def parse_quantity_g(quantity: str | None) -> float | None:
    """'100 g' → 100, '50гр' → 50, '0,9 л' → 900."""
    if not quantity:
        return None
    m = _QTY.search(quantity.replace(" ", " "))
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    unit = m.group(2).lower()
    return value * 1000 if unit in ("кг", "kg", "л", "l") else value


@dataclass
class OffProduct:
    code: str
    name: str | None
    brand: str | None
    net_weight_g: float | None
    kcal: float | None
    protein: float | None
    fat: float | None
    carbs: float | None
    sugar: float | None
    health_score: int | None
    reasons: list[str] = field(default_factory=list)

    @property
    def has_nutrition(self) -> bool:
        return self.kcal is not None


def _num(n: dict, key: str) -> float | None:
    v = n.get(key)
    try:
        return round(float(v), 2) if v is not None else None
    except (TypeError, ValueError):
        return None


async def lookup(code: str, http: httpx.AsyncClient) -> OffProduct | None:
    if not get_settings().openfoodfacts_enabled or not valid_gtin(code):
        return None
    try:
        resp = await http.get(
            API.format(code=code), params={"fields": FIELDS}, headers={"User-Agent": USER_AGENT}, timeout=8
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (httpx.HTTPError, ValueError) as e:
        log.info("openfoodfacts %s: %s", code, e)
        return None
    if data.get("status") != 1 or not data.get("product"):
        return None
    p = data["product"]
    n = p.get("nutriments") or {}
    kcal = _num(n, "energy-kcal_100g")
    if kcal is None and _num(n, "energy_100g") is not None:
        kcal = round(_num(n, "energy_100g") / 4.184, 2)  # кДж → ккал
    reasons = []
    if p.get("nova_group") == 4:
        reasons.append("ultra_processed")
    sugar = _num(n, "sugars_100g")
    if sugar is not None and sugar >= 22.5:  # «высокое содержание сахара» по критериям Nutri-Score/FSA
        reasons.append("sugar")
    return OffProduct(
        code=code,
        name=p.get("product_name_ru") or p.get("product_name") or None,
        brand=(p.get("brands") or "").split(",")[0].strip() or None,
        net_weight_g=parse_quantity_g(p.get("quantity")),
        kcal=kcal,
        protein=_num(n, "proteins_100g"),
        fat=_num(n, "fat_100g"),
        carbs=_num(n, "carbohydrates_100g"),
        sugar=sugar,
        health_score=NUTRISCORE_TO_HEALTH.get((p.get("nutriscore_grade") or "").lower()),
        reasons=reasons,
    )
