"""Универсальный обработчик: QR — ссылка на электронную копию чека на сайте ОФД/налоговой.

Открываем только домены из белого списка (защита от SSRF и рекламных QR), достаём текст
страницы и отдаём его Claude со structured output. Специализированные парсеры конкретных
ОФД можно добавлять поверх, но этот путь сразу работает для новых стран и операторов.
"""

import json
import logging
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from app.schemas.extraction import ReceiptData
from app.services.receipts.extract import extraction_to_data, extract_from_text

log = logging.getLogger(__name__)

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
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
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
        resp = await http.get(url, follow_redirects=True, timeout=20)
        if host_country(str(resp.url)) is None:  # редирект увёл на сторонний сайт
            log.warning("fiscal redirect left whitelist: %s", resp.url)
            return None
        if resp.status_code != 200 or len(resp.content) > MAX_PAGE_BYTES:
            return None
        ctype = resp.headers.get("content-type", "")
        if "json" in ctype:
            page_text = json.dumps(resp.json(), ensure_ascii=False)[:MAX_TEXT_CHARS]
        else:
            page_text = html_to_text(resp.text)
        if len(page_text) < MIN_TEXT_CHARS:
            log.info("fiscal page too short (%d chars), likely JS-only: %s", len(page_text), url)
            return None
        extraction = await extract_from_text(page_text, country_hint=country)
        if not extraction.is_receipt or not extraction.items:
            return None
        data = extraction_to_data(extraction, source="qr_ai")
        data.country = data.country or country
        data.raw = {"url": url}
        return data
