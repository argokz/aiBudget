"""Извлечение данных чека через Claude: из фото или из текста страницы фискального портала."""

import base64
import io
from datetime import datetime
from decimal import Decimal

from PIL import Image, ImageOps

from app.schemas.extraction import ReceiptData, ReceiptExtraction
from app.services.ai import client as ai

SYSTEM = """Ты — модуль распознавания кассовых чеков в приложении семейного бюджета.
Чеки бывают из Казахстана, Узбекистана, России, Кыргызстана и других стран, на русском,
казахском, узбекском, английском и других языках.

Правила:
- Переноси названия позиций ровно как напечатано (не переводи, не исправляй).
- quantity — количество; для весового товара (кг) — вес, unit="kg".
- total позиции — сумма к оплате по строке с учётом скидки на эту строку.
- Не выдумывай позиции и суммы. Если строка не читается — пропусти её.
- Не включай в items итоги, НДС, сдачу, бонусы, способ оплаты.
- Валюту определяй по стране/символам: ₸/тг → KZT, сум → UZS, ₽/руб → RUB, сом → KGS.
- Дату пиши в ISO 8601 без часового пояса (локальное время чека).
- tax_id — только цифры БИН/ИИН/ИНН/СТИР продавца.
- fiscal_id — фискальный признак (ФП), kkm_code — «Код ККМ КГД» / РНМ, ofd_operator — оператор фискальных
  данных («ОФД - АО Казахтелеком» → «Казахтелеком»). Переписывай цифры очень внимательно.
- Нефискальный чек (пречек, «копия клиента», чек кафе без ФП и QR) — тоже чек покупки: is_receipt=true.
- Название, обрезанное по ширине ленты («ЛАТТЕ ВИШНЯ ШОКОЛАД 0.»), переписывай как есть, не дописывай.
- Суммы позиций и итог переписывай как напечатано, даже если они не сходятся — не «исправляй» цифры.
- Если это не чек покупки (меню, реклама, квитанция без покупок) — is_receipt=false и пустой items."""

MAX_SIDE = 2000


def _prepare_image(image_bytes: bytes) -> tuple[str, str]:
    """Поворот по EXIF и уменьшение до разумного размера → (media_type, base64)."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return "image/jpeg", base64.standard_b64encode(buf.getvalue()).decode()


async def extract_from_image(image_bytes: bytes, country_hint: str | None = None) -> ReceiptExtraction:
    media_type, data = _prepare_image(image_bytes)
    hint = f" Вероятная страна: {country_hint}." if country_hint else ""
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}},
        {"type": "text", "text": f"Распознай этот чек.{hint}"},
    ]
    return await ai.parse(ReceiptExtraction, content, system=SYSTEM)


async def extract_from_text(page_text: str, country_hint: str | None = None) -> ReceiptExtraction:
    hint = f" Страна портала: {country_hint}." if country_hint else ""
    content = [
        {
            "type": "text",
            "text": f"Ниже текст страницы электронной копии чека с фискального портала.{hint}\n"
            f"Извлеки данные чека.\n\n<page>\n{page_text}\n</page>",
        }
    ]
    return await ai.parse(ReceiptExtraction, content, system=SYSTEM)


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def extraction_to_data(e: ReceiptExtraction, source: str) -> ReceiptData:
    return ReceiptData(
        source=source,
        store_name=e.store_name,
        store_chain=e.store_chain,
        tax_id="".join(ch for ch in (e.tax_id or "") if ch.isdigit()) or None,
        address=e.address,
        country=(e.country or "").upper()[:2] or None,
        currency=(e.currency or "").upper()[:3] or None,
        purchased_at=_parse_dt(e.purchased_at),
        total=Decimal(str(e.total)) if e.total is not None else None,
        fiscal_id=e.fiscal_id,
        items=e.items,
    )
