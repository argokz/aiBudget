"""Казахстан, ОФД ТОО «Smartcontract» — WOFD (кассы Webkassa, consumer.wofd.kz).

QR на чеке: http://consumer.wofd.kz?i=<фискальный признак>&f=<РНМ>&s=<сумма>&t=<YYYYMMDDTHHMMSS>
(редиректит на SPA cabinet.wofd.kz/consumer). Страница проверки берёт чек из открытого API:
GET https://cabinet.wofd.kz/api/tickets?registrationNumber=<РНМ>&ticketNumber=<ФП>[&ticketDate=YYYY-MM-DD]
→ {"found": 1, "ticket": [{"text": "<строка чека, 48 символов>", "style": 0}, …], "ticketUrl": …}

Структурированных позиций API не отдаёт — только напечатанные строки, поэтому разбираем текст.
Формат снят с реального чека (декабрь 2026). ФИО кассира в чеке есть — не сохраняем.
"""

import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlsplit

import httpx

from app.schemas.extraction import ExtractedItem, ReceiptData
from app.services.receipts.qr.kz_oofd import clean_address

log = logging.getLogger(__name__)

API_URL = "https://cabinet.wofd.kz/api/tickets"
HOSTS = {"consumer.wofd.kz", "cabinet.wofd.kz", "wofd.kz", "www.wofd.kz"}
REQUIRED = ("i", "f")

_NUM = r"-?\d[\d\s]*(?:[.,]\d+)?"
# «1 (Дана/Штука) x 8 700,00₸ = 8 700,00₸», «0,868 (Килограмм) x 540,00₸ = 468,72₸»
ITEM_LINE = re.compile(
    rf"^(?P<qty>{_NUM})\s*\((?P<unit>[^)]*)\)\s*[xх×*]\s*(?P<price>{_NUM})\s*₸?\s*=\s*(?P<total>{_NUM})\s*₸?$"
)
ADJUST_LINE = re.compile(rf"(?P<kind>скидка|жеңілдік|наценка|үстеме)[^\d-]*(?P<sum>{_NUM})\s*₸?\s*$", re.I)
TOTAL_LINE = re.compile(rf"ИТОГО\s*:?\s*(?P<sum>{_NUM})", re.I)
TIME_LINE = re.compile(r"(\d{2}\.\d{2}\.\d{4})\s+(\d{2}:\d{2}(?::\d{2})?)")
BIN_LINE = re.compile(r"(?:БСН/БИН|БИН|ИИН)\D*(\d{12})")
LEGAL_FORM = re.compile(r"^(TOO|ТОО|ИП|АО|ЖШС|LLP)\b\.?\s*", re.I)


def parse_qr(text: str) -> dict[str, str] | None:
    try:
        parts = urlsplit(text.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or (parts.hostname or "").lower() not in HOSTS:
        return None
    query = dict(parse_qsl(parts.query))
    return query if all(query.get(k) for k in REQUIRED) else None


def _num(text: str) -> Decimal:
    return Decimal(re.sub(r"\s", "", text).replace(",", "."))


def _unit(unit_text: str, qty: Decimal) -> str:
    u = unit_text.lower()
    if "килограмм" in u or re.search(r"\bкг\b", u):
        return "kg"
    if "литр" in u or re.fullmatch(r"\s*л\.?\s*", u):
        return "l"
    return "pcs" if qty == qty.to_integral_value() else "kg"


def clean_org(line: str) -> tuple[str | None, str | None]:
    """'TOO «ABC MARKET»' → ('ТОО «ABC MARKET»', 'ABC MARKET'); латинское TOO на чеках Webkassa — это ТОО."""
    t = line.strip()
    if not t:
        return None, None
    form = None
    if m := LEGAL_FORM.match(t):
        form = {"TOO": "ТОО", "LLP": "ТОО"}.get(m.group(1).upper(), m.group(1).upper())
        t = t[m.end():]
    core = t.strip(' "«»\'')
    if not core:
        return line.strip(), None
    return (f"{form} «{core}»" if form else core), core


def _items(lines: list[str]) -> list[ExtractedItem]:
    """Позиции между строкой из звёздочек и первой строкой из дефисов: название (1+ строк) → строка расчёта."""
    try:
        start = next(i for i, line in enumerate(lines) if re.fullmatch(r"\*{10,}", line.strip()))
    except StopIteration:
        return []
    items: list[ExtractedItem] = []
    name_parts: list[str] = []
    for line in lines[start + 1:]:
        s = line.strip()
        if re.fullmatch(r"-{10,}", s):
            break
        if m := ITEM_LINE.match(s):
            qty = _num(m["qty"])
            # Webkassa дописывает к названию количество («Торт 1 шт.»); объём/вес упаковки («1 л») не трогаем
            name = re.sub(r"\s+\d+([.,]\d+)?\s*шт\.?$", "", " ".join(name_parts)).strip()
            items.append(ExtractedItem(
                name=name or " ".join(name_parts),
                quantity=float(qty),
                unit=_unit(m["unit"], qty),
                unit_price=float(_num(m["price"])),
                total=float(_num(m["total"])),
            ))
            name_parts = []
        elif items and not name_parts and (adj := ADJUST_LINE.search(s)):
            amount = abs(_num(adj["sum"]))
            sign = -1 if adj["kind"].lower() in ("скидка", "жеңілдік") else 1
            items[-1].total = float(Decimal(str(items[-1].total)) + sign * amount)
        elif s:
            name_parts.append(s)
    return items


def _address(lines: list[str]) -> str | None:
    """Адрес напечатан после итога, до строки «ФДО:/ОФД:» — сначала по-казахски, потом по-русски."""
    try:
        total_at = next(i for i, line in enumerate(lines) if TOTAL_LINE.search(line))
    except StopIteration:
        return None
    block = []
    for line in lines[total_at + 1:]:
        s = line.strip()
        if re.match(r"(ФДО|ОФД|Сайт)\s*:", s, re.I):
            break
        if s and not re.fullmatch(r"-{10,}", s):
            block.append(s)
    text = re.sub(r"\s+", " ", " ".join(block))
    if not text:
        return None
    # русская часть начинается с «г.» (у казахской — «қ.»); clean_address отрезает всё до неё
    text = re.sub(r",?\s*р\.\s?а\.\s*им\.[^,]+", "", text)
    return clean_address(text)


def parse_ticket(payload: dict, qr: dict[str, str]) -> ReceiptData | None:
    if payload.get("found") != 1 or not isinstance(payload.get("ticket"), list):
        return None
    lines = [str(row.get("text") or "") for row in payload["ticket"] if isinstance(row, dict)]
    head = " ".join(lines[:6]).lower()
    if "возврат" in head or "қайтару" in head:
        log.info("wofd: not a sale")
        return None
    items = _items(lines)
    if not items:
        return None

    store_name, chain = clean_org(lines[0]) if lines else (None, None)
    tax_id = next((m[1] for line in lines[:4] if (m := BIN_LINE.search(line))), None)
    when = None
    for line in lines:
        if ("ВРЕМЯ" in line.upper() or "УАҚЫТЫ" in line.upper()) and (m := TIME_LINE.search(line)):
            fmt = "%d.%m.%Y %H:%M:%S" if m[2].count(":") == 2 else "%d.%m.%Y %H:%M"
            when = datetime.strptime(f"{m[1]} {m[2]}", fmt)  # местное время кассы
            break
    total = None
    for line in lines:
        if m := TOTAL_LINE.search(line):
            try:
                total = _num(m["sum"])
            except InvalidOperation:
                total = None
            break
    if total is None and qr.get("s"):
        total = Decimal(qr["s"])
    return ReceiptData(
        source="qr",
        store_name=store_name,
        store_chain=chain,
        tax_id=tax_id,
        address=_address(lines),
        country="KZ",
        currency="KZT",
        purchased_at=when,
        total=total,
        fiscal_id=f"KZ-WOFD-{qr['f']}-{qr['i']}",
        items=items,
        raw={"ofd": "wofd", "kkm": qr["f"]},  # ФИО кассира и сырой текст не храним
    )


async def _fetch(qr: dict[str, str], http: httpx.AsyncClient) -> ReceiptData | None:
    params = {"registrationNumber": qr["f"], "ticketNumber": qr["i"]}
    if qr.get("t"):
        try:
            params["ticketDate"] = datetime.strptime(qr["t"][:8], "%Y%m%d").strftime("%Y-%m-%d")
        except ValueError:
            pass
    resp = await http.get(API_URL, params=params, timeout=20, headers={"Accept": "application/json"})
    if resp.status_code != 200:
        log.info("wofd: HTTP %s", resp.status_code)
        return None
    return parse_ticket(resp.json(), qr)


class KzWofdHandler:
    name = "kz_wofd"
    country = "KZ"

    def match(self, text: str) -> bool:
        return parse_qr(text) is not None

    async def fetch(self, text: str, http: httpx.AsyncClient) -> ReceiptData | None:
        return await _fetch(parse_qr(text), http)


def looks_like_wofd(operator: str | None) -> bool:
    o = (operator or "").lower()
    return any(w in o for w in ("wofd", "smartcontract", "webkassa", "смарт"))


async def fetch_by_requisites(
    fiscal_sign: str | None, kkm_code: str | None, when: datetime | None, http: httpx.AsyncClient
) -> ReceiptData | None:
    """Чек WOFD по напечатанным РНМ и ФП (когда QR не читается). Сумма и время для поиска не нужны."""
    fs = re.sub(r"\D", "", fiscal_sign or "")
    kkm = re.sub(r"\D", "", kkm_code or "")
    if not (fs and len(kkm) == 12):
        return None
    qr = {"i": fs, "f": kkm}
    if when:
        qr["t"] = when.strftime("%Y%m%dT%H%M%S")
    data = await _fetch(qr, http)
    if data is not None:
        data.source = "ofd"
    return data
