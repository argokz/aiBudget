"""Реестр обработчиков QR. Порядок важен: специализированные парсеры — раньше универсального."""

import logging

import httpx

from app.schemas.extraction import ReceiptData
from app.services.ai.client import AIError
from app.services.receipts.qr.base import QRHandler
from app.services.receipts.qr.fiscal_page import FiscalPageHandler
from app.services.receipts.qr.kz_oofd import KzOofdHandler
from app.services.receipts.qr.kz_wofd import KzWofdHandler
from app.services.receipts.qr.ru_fns import RuFnsHandler

log = logging.getLogger(__name__)

HANDLERS: list[QRHandler] = [
    KzOofdHandler(),  # Казахстан, ОФД «Казахтелеком»: точный JSON без ИИ
    KzWofdHandler(),  # Казахстан, WOFD (Smartcontract / Webkassa): текст чека без ИИ
    RuFnsHandler(),
    # Сюда добавляются точные парсеры конкретных ОФД (KZ/UZ/…) по мере сбора реальных чеков.
    FiscalPageHandler(),
]


def is_fiscal_qr(text: str) -> bool:
    return any(h.match(text) for h in HANDLERS)


async def fetch_from_qr(texts: list[str], http: httpx.AsyncClient) -> tuple[ReceiptData | None, str | None]:
    """Возвращает (данные, исходный текст QR). Рекламные/посторонние QR игнорируются."""
    fallback: tuple[ReceiptData | None, str | None] = (None, None)
    for text in texts:
        for handler in HANDLERS:
            if not handler.match(text):
                continue
            try:
                data = await handler.fetch(text, http)
            except (httpx.HTTPError, ValueError, KeyError, AIError) as e:
                log.warning("QR handler %s failed (%s)", handler.name, type(e).__name__)
                data = None
            if data is not None and data.items:
                return data, text
            if fallback[1] is None or (fallback[0] is None and data is not None):
                fallback = data, text
            # На снимке могут быть другие QR. Для этого QR сохраняем приоритет обработчика.
            break
    return fallback
