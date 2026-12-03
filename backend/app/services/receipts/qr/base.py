from typing import Protocol

import httpx

from app.schemas.extraction import ReceiptData


class QRHandler(Protocol):
    name: str
    country: str

    def match(self, text: str) -> bool: ...

    async def fetch(self, text: str, http: httpx.AsyncClient) -> ReceiptData | None:
        """Полные данные чека, частичные (только шапка — позиции дорисует распознавание фото) или None."""
        ...
