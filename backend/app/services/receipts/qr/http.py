"""HTTP-клиент для фискальных порталов.

Некоторые порталы (например, consumer.oofd.kz) отдают неполную TLS-цепочку: браузер достраивает её сам,
а Python — нет. Добавляем к стандартным корневым сертификатам недостающие промежуточные из папки certs/.
Проверка сертификата при этом остаётся полной.
"""

import ssl
from functools import lru_cache
from pathlib import Path

import certifi
import httpx

CERTS_DIR = Path(__file__).parent / "certs"
USER_AGENT = "Mozilla/5.0 (compatible; aiBudget/0.1)"


@lru_cache
def fiscal_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    for pem in sorted(CERTS_DIR.glob("*.pem")):
        ctx.load_verify_locations(cafile=str(pem))
    return ctx


def fiscal_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        verify=fiscal_ssl_context(),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"},
        timeout=20,
    )
