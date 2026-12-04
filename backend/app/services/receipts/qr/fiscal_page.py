"""Универсальный обработчик: QR — ссылка на электронную копию чека на сайте ОФД/налоговой.

Открываем только домены из белого списка (защита от SSRF и рекламных QR), достаём текст
страницы и отдаём его Claude со structured output. Специализированные парсеры конкретных
ОФД можно добавлять поверх, но этот путь сразу работает для новых стран и операторов.
"""

import json
import logging
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.schemas.extraction import ReceiptData
from app.services.receipts.extract import extraction_to_data, extract_from_text

log = logging.getLogger(__name__)

MAX_REDIRECTS = 3
MAX_PAGE_BYTES = 2_000_000
MAX_TEXT_CHARS = 40_000
MIN_TEXT_CHARS = 80  # меньше — скорее всего SPA-заглушка без данных

# Суффиксы доменов фискальных порталов: страна → домены.
FISCAL_DOMAINS: dict[str, tuple[str, ...]] = {
    # Казахстан: операторы фискальных данных и КГД
    "KZ": ("oofd.kz", "ofd1.kz", "kofd.kz", "ofd.kz", "wofd.kz", "kgd.gov.kz", "salyk.kz"),
    # Узбекистан: ГНК
    "UZ": ("ofd.soliq.uz", "soliq.uz"),
    # Кыргызстан: ГНС
    "KG": ("salyk.kg", "kkm.salyk.kg", "tax.salyk.kg"),
    # Беларусь, Армения, Грузия, Азербайджан, Украина — порталы проверки чеков
    "BY": ("nalog.gov.by", "portal.nalog.gov.by"),
    "AM": ("e-hdm.taxservice.am", "taxservice.am"),
    "GE": ("rs.ge",),
    "AZ": ("monitoring.e-kassa.gov.az", "e-kassa.gov.az"),
    "UA": ("cabinet.tax.gov.ua", "tax.gov.ua"),
}


def host_country(url: str) -> str | None:
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        return None
    if port is not None and port != (443 if parts.scheme == "https" else 80):
        return None
    host = parts.hostname.lower()
    for country, domains in FISCAL_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return country
    return None


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    # Встроенные JSON-данные (Next.js/Nuxt и т.п.) часто содержат сам чек
    embedded = [
        s.string for s in soup.find_all("script", type=lambda t: t and "json" in t) if s.string
    ]
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    if embedded:
        text += "\n\nВстроенные данные страницы:\n" + "\n".join(embedded)
    return text[:MAX_TEXT_CHARS]


class FiscalPageHandler:
    name = "fiscal_page"
    country = "*"

    def match(self, text: str) -> bool:
        return host_country(text) is not None

    async def fetch(self, text: str, http: httpx.AsyncClient) -> ReceiptData | None:
        url = text.strip()
        country = host_country(url)
        if country is None:
            return None
        for _ in range(MAX_REDIRECTS + 1):
            async with http.stream("GET", url, follow_redirects=False, timeout=20) as response:
                if response.has_redirect_location:
                    target = urljoin(url, response.headers["location"])
                    if host_country(target) != country or (url.startswith("https:") and target.startswith("http:")):
                        log.warning("Fiscal portal redirect rejected")
                        return None
                    url = target
                    continue
                if response.status_code != 200:
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
                    if len(body) + len(chunk) > MAX_PAGE_BYTES:
                        return None
                    body.extend(chunk)
                if "json" in response.headers.get("content-type", ""):
                    page_text = json.dumps(json.loads(body), ensure_ascii=False)[:MAX_TEXT_CHARS]
                else:
                    page_text = html_to_text(body.decode(response.encoding or "utf-8", errors="replace"))
                break
        else:
            return None
        if len(page_text) < MIN_TEXT_CHARS:
            log.info("Fiscal page too short (%d chars)", len(page_text))
            return None
        extraction = await extract_from_text(page_text, country_hint=country)
        if not extraction.is_receipt or not extraction.items:
            return None
        data = extraction_to_data(extraction, source="qr_ai")
        data.country = data.country or country
        data.raw = {"url": url}
        return data
