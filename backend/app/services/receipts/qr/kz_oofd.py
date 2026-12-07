"""Казахстан, ОФД АО «Казахтелеком» (consumer.oofd.kz).

QR на чеке: http://consumer.oofd.kz?i=<фискальный признак>&f=<код ККМ КГД>&s=<сумма>&t=<YYYYMMDDTHHMMSS>.
Сайт — SPA, сам чек отдаёт JSON-API, которым пользуется страница проверки:
GET https://consumer.oofd.kz/api/consumer-proxy/api/tickets/get-by-url?f=&i=&s=&t=
Формат снят с реального чека (декабрь 2026).
"""

import logging
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

import httpx

from app.schemas.extraction import ExtractedItem, ReceiptData

log = logging.getLogger(__name__)

API_URL = "https://consumer.oofd.kz/api/consumer-proxy/api/tickets/get-by-url"
HOSTS = {"consumer.oofd.kz", "oofd.kz", "www.oofd.kz"}
REQUIRED = ("i", "f", "s", "t")
OPERATION_SELL = 2  # 3 — возврат продажи
# Типы строк чека (протокол ОФД): 1 — товар, 2 — сторно товара, 3 — наценка, 4 — сторно наценки,
# 5 — скидка, 6 — сторно скидки. Наценка/скидка отдельной строкой относится к товару перед ней.
ITEM_COMMODITY, ITEM_MARKUP, ITEM_DISCOUNT = 1, 3, 5
# Единицы измерения по ОКЕИ (measureUnitCode)
UNIT_CODES = {"166": "kg", "112": "l", "796": "pcs"}

LEGAL_FORMS = [
    (r"ТОВАРИЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ", "ТОО"),
    (r"ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ", "ИП"),
    (r"АКЦИОНЕРНОЕ ОБЩЕСТВО", "АО"),
    (r"ЖАУАПКЕРШІЛІГІ ШЕКТЕУЛІ СЕРІКТЕСТІГІ", "ЖШС"),
]


def parse_qr(text: str) -> dict[str, str] | None:
    try:
        parts = urlsplit(text.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or (parts.hostname or "").lower() not in HOSTS:
        return None
    query = dict(parse_qsl(parts.query))
    return query if all(query.get(k) for k in REQUIRED) else None


def clean_org(title: str | None) -> tuple[str | None, str | None]:
    """'"ТОВАРИЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ \\"ВЕСНА\\""' → ('ТОО «Весна»', 'Весна')."""
    if not title:
        return None, None
    t = title.replace('\\"', '"').strip().strip('"').strip()
    form = None
    for pattern, short in LEGAL_FORMS:
        if re.match(pattern, t, flags=re.IGNORECASE):
            form, t = short, re.sub(pattern, "", t, count=1, flags=re.IGNORECASE).strip()
            break
    core = t.strip(' "«»\'')
    if core.isupper():
        core = core.title()
    if not core:
        return title, None
    return (f"{form} «{core}»" if form else core), core


def clean_address(address: str | None) -> str | None:
    """Убираем повторы области/района и «н.п.» (нежилое помещение): так адрес лучше геокодируется."""
    if not address:
        return None
    a = re.sub(r"\s+", " ", address).strip(" ,")
    city = re.search(r"\b(г\.|город)\s*[^,]+", a)
    if city:
        a = a[city.start():]
    a = re.sub(r",?\s*н\.\s?п\.\s?\S+$", "", a).strip(" ,")
    return a or None


def _unit(name: str, quantity: float, code: str | None = None) -> str:
    if code in UNIT_CODES:
        return UNIT_CODES[code]
    if quantity != int(quantity) or re.search(r"\bвес\b|\bвес\.|\bкг\b", name.lower()):
        return "kg"
    return "pcs"


def parse_ticket(payload: dict, qr: dict[str, str]) -> ReceiptData | None:
    ticket = payload.get("ticket") or {}
    if ticket.get("operationType", OPERATION_SELL) != OPERATION_SELL:
        log.info("oofd: not a sale (operationType=%s)", ticket.get("operationType"))
        return None
    items: list[ExtractedItem] = []
    for row in ticket.get("items") or []:
        kind = row.get("itemType", ITEM_COMMODITY)
        if kind in (ITEM_DISCOUNT, ITEM_MARKUP):
            adj = row.get("discount") if kind == ITEM_DISCOUNT else row.get("markup")
            if items and isinstance(adj, dict) and adj.get("sum"):
                sign = -1 if kind == ITEM_DISCOUNT else 1
                last = items[-1]
                last.total = float(Decimal(str(last.total)) + sign * Decimal(str(adj["sum"])))
            continue
        if kind != ITEM_COMMODITY or not row.get("commodity"):
            continue  # сторно и прочее в итог не входят
        c = row["commodity"]
        total = Decimal(str(c.get("sum") or 0))
        for adj, sign in ((row.get("discount"), -1), (row.get("markup"), 1)):
            if isinstance(adj, dict) and adj.get("sum"):
                total += sign * Decimal(str(adj["sum"]))
        quantity = float(c.get("quantity") or 1)
        items.append(ExtractedItem(
            name=(c.get("name") or "").strip(),
            quantity=quantity,
            unit=_unit(c.get("name") or "", quantity, str(c.get("measureUnitCode") or "") or None),
            unit_price=float(c["price"]) if c.get("price") is not None else None,
            total=float(total),
            barcode=c.get("barcode") or (c.get("ntin") or None),
        ))
    if not items:
        return None

    store_name, chain = clean_org(payload.get("orgTitle"))
    when = None
    if ticket.get("transactionDate"):
        try:
            when = datetime.fromisoformat(ticket["transactionDate"])  # местное время кассы, без пояса
        except ValueError:
            when = None
    return ReceiptData(
        source="qr",
        store_name=store_name,
        store_chain=chain,
        tax_id=(payload.get("orgId") or "").strip() or None,
        address=clean_address(payload.get("retailPlaceAddress")),
        country="KZ",
        currency="KZT",
        purchased_at=when,
        total=Decimal(str(ticket.get("totalSum") or qr["s"])),
        fiscal_id=f"KZ-OOFD-{qr['f']}-{ticket.get('fiscalId') or qr['i']}",
        items=items,
        # минимум для разбора проблем; ФИО кассира и сырые payload не храним
        raw={"ofd": "kazakhtelecom", "kkm": payload.get("kkmFnsId"), "payments": ticket.get("payments")},
    )


class KzOofdHandler:
    name = "kz_oofd"
    country = "KZ"

    def match(self, text: str) -> bool:
        return parse_qr(text) is not None

    async def fetch(self, text: str, http: httpx.AsyncClient) -> ReceiptData | None:
        qr = parse_qr(text)
        resp = await http.get(API_URL, params={k: qr[k] for k in ("f", "i", "s", "t")}, timeout=20)
        if resp.status_code != 200:
            code = None
            try:
                code = resp.json().get("code")
            except ValueError:
                pass
            # TICKET_NOT_FOUND бывает, если касса ещё не передала чек в ОФД — тогда распознаем по фото
            log.info("oofd: HTTP %s %s", resp.status_code, code)
            return None
        return parse_ticket(resp.json(), qr)


def looks_like_kazakhtelecom(operator: str | None) -> bool:
    """Оператор не напечатан — тоже пробуем (один лёгкий запрос); напечатан другой — не беспокоим API."""
    if not operator:
        return True
    o = operator.lower()
    return "казахтелеком" in o or "kazakhtelecom" in o or "oofd" in o


async def fetch_by_requisites(
    fiscal_sign: str | None,
    kkm_code: str | None,
    total: Decimal | float | None,
    when: datetime | None,
    http: httpx.AsyncClient,
) -> ReceiptData | None:
    """Чек из ОФД по реквизитам, напечатанным на бумаге (когда QR смят и не читается).

    API принимает время с точностью до минуты (как форма проверки на сайте) и сумму без копеек.
    """
    fs = re.sub(r"\D", "", fiscal_sign or "")
    kkm = re.sub(r"\D", "", kkm_code or "")
    if not (fs and kkm and total and when):
        return None
    qr = {"i": fs, "f": kkm, "s": f"{Decimal(str(total)):.2f}", "t": when.strftime("%Y%m%dT%H%M")}
    resp = await http.get(API_URL, params={k: qr[k] for k in ("f", "i", "s", "t")}, timeout=20)
    if resp.status_code != 200:
        log.info("oofd by requisites: HTTP %s", resp.status_code)
        return None
    data = parse_ticket(resp.json(), qr)
    if data is not None:
        data.source = "ofd"
    return data
