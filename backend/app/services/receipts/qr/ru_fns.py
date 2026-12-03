"""Россия: QR вида t=20261130T1842&s=1234.50&fn=…&i=…&fp=…&n=1.

Если задан PROVERKACHEKA_TOKEN — получаем полный состав чека; иначе отдаём шапку
(сумма, дата, фискальный признак), а позиции распознаются по фото.
"""

import logging
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl

import httpx

from app.config import get_settings
from app.schemas.extraction import ExtractedItem, ReceiptData

log = logging.getLogger(__name__)

PROVERKACHEKA_URL = "https://proverkacheka.com/api/v1/check/get"
REQUIRED = {"t", "s", "fn", "i", "fp"}


def parse_fns_qr(text: str) -> dict[str, str] | None:
    fields = dict(parse_qsl(text.strip(), keep_blank_values=True))
    return fields if REQUIRED <= fields.keys() else None


def _parse_dt(value: str) -> datetime | None:
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


class RuFnsHandler:
    name = "ru_fns"
    country = "RU"

    def match(self, text: str) -> bool:
        return parse_fns_qr(text) is not None

    async def fetch(self, text: str, http: httpx.AsyncClient) -> ReceiptData | None:
        fields = parse_fns_qr(text)
        try:
            total = Decimal(fields["s"])
        except InvalidOperation:
            total = None
        header = ReceiptData(
            source="qr",
            country="RU",
            currency="RUB",
            purchased_at=_parse_dt(fields["t"]),
            total=total,
            fiscal_id=f"{fields['fn']}-{fields['i']}-{fields['fp']}",
            raw={"qr": fields},
        )
        token = get_settings().proverkacheka_token
        if not token:
            return header
        resp = await http.post(PROVERKACHEKA_URL, data={"token": token, "qrraw": text.strip()}, timeout=20)
        payload = resp.json() if resp.status_code == 200 else {}
        if payload.get("code") != 1:
            log.info("proverkacheka: no data (code=%s)", payload.get("code"))
            return header
        doc = payload["data"]["json"]
        header.items = [
            ExtractedItem(
                name=it["name"],
                quantity=float(it.get("quantity", 1)),
                unit="kg" if it.get("itemsQuantityMeasure") == 11 else "pcs",
                unit_price=it.get("price", 0) / 100,
                total=it.get("sum", 0) / 100,
                barcode=None,
            )
            for it in doc.get("items", [])
        ]
        header.store_name = doc.get("user") or doc.get("retailPlace")
        header.tax_id = (doc.get("userInn") or "").strip() or None
        header.address = doc.get("retailPlaceAddress") or doc.get("retailPlace")
        if doc.get("totalSum") is not None:
            header.total = Decimal(doc["totalSum"]) / 100
        header.raw = {"qr": fields, "fns": doc}
        return header
