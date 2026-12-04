from decimal import Decimal

import httpx
import respx

from app.schemas.extraction import ReceiptData
from app.services.receipts.qr.fiscal_page import FiscalPageHandler, host_country, html_to_text
from app.services.receipts.qr.registry import fetch_from_qr, is_fiscal_qr
from app.services.receipts.qr.ru_fns import RuFnsHandler, parse_fns_qr

KZ_URL = "https://consumer.ofd1.kz/t/?i=1234567890&f=010101012345&s=4370.00&t=20261130T184200"  # другой ОФД: универсальный путь
UZ_URL = "https://ofd.soliq.uz/check?t=EZ000000000030&r=123456789&c=20261130171340&s=854971301623"
RU_QR = "t=20261130T1842&s=1234.50&fn=9289000100279016&i=3417&fp=1286218063&n=1"


def test_host_country():
    assert host_country(KZ_URL) == "KZ"
    assert host_country("http://kgd.gov.kz/ru/check?x=1") == "KZ"
    assert host_country(UZ_URL) == "UZ"
    assert host_country("https://kkm.salyk.kg/check?x=1") == "KG"
    # посторонние и поддельные домены не открываем
    assert host_country("https://magnum.kz/promo") is None
    assert host_country("https://oofd.kz.evil.com/x") is None
    assert host_country("https://evil-oofd.kz/x") is None
    assert host_country("ftp://oofd.kz/x") is None
    assert host_country("просто текст") is None


def test_is_fiscal_qr():
    assert is_fiscal_qr(KZ_URL)
    assert is_fiscal_qr(RU_QR)
    assert not is_fiscal_qr("https://instagram.com/magnum")


def test_parse_fns_qr():
    assert parse_fns_qr(RU_QR)["fn"] == "9289000100279016"
    assert parse_fns_qr("t=1&s=2") is None


async def test_ru_header_without_token():
    async with httpx.AsyncClient() as http:
        data = await RuFnsHandler().fetch(RU_QR, http)
    assert data.total == Decimal("1234.50")
    assert data.currency == "RUB"
    assert data.purchased_at.year == 2026 and data.purchased_at.hour == 18
    assert data.items == []


def test_html_to_text_strips_scripts():
    html = "<html><script>var x=1</script><style>.a{}</style><div>Молоко <b>650</b></div>" \
           '<script type="application/json">{"total": 4370}</script></html>'
    text = html_to_text(html)
    assert "Молоко" in text and "650" in text
    assert "var x" not in text
    assert '"total": 4370' in text


@respx.mock
async def test_fiscal_page_kz(fake_ai):
    page = "<html><body>" + "<p>ТОО Magnum · Молоко 3.2% 2 x 650 = 1300</p>" * 5 + "</body></html>"
    respx.get(KZ_URL).mock(return_value=httpx.Response(200, text=page, headers={"content-type": "text/html"}))
    async with httpx.AsyncClient() as http:
        data, used = await fetch_from_qr(["https://instagram.com/x", KZ_URL], http)
    assert used == KZ_URL
    assert isinstance(data, ReceiptData) and data.source == "qr_ai"
    assert data.country == "KZ" and len(data.items) == 4
    assert fake_ai.calls == ["ReceiptExtraction"]


async def test_fiscal_page_redirect_outside_whitelist(fake_ai):
    requested = []

    def redirect(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.com/x"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as http:
        assert await FiscalPageHandler().fetch(KZ_URL, http) is None
    assert requested == [KZ_URL]
    assert fake_ai.calls == []


@respx.mock
async def test_fiscal_page_spa_stub_falls_back(fake_ai):
    respx.get(UZ_URL).mock(return_value=httpx.Response(200, text="<div id=app></div><script>app()</script>"))
    async with httpx.AsyncClient() as http:
        data, used = await fetch_from_qr([UZ_URL], http)
    assert data is None and used == UZ_URL  # распознан как фискальный, но данных нет → пойдём по фото
    assert fake_ai.calls == []

@respx.mock
async def test_second_qr_can_provide_items(fake_ai):
    respx.get(UZ_URL).mock(return_value=httpx.Response(404))
    respx.get(KZ_URL).mock(return_value=httpx.Response(200, text="<p>Молоко 650 тенге</p>" * 8))
    async with httpx.AsyncClient() as http:
        data, used = await fetch_from_qr([UZ_URL, KZ_URL], http)
    assert used == KZ_URL and data.items


async def test_fiscal_page_follows_relative_redirect(fake_ai):
    requested = []

    def portal(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path == "/t/":
            return httpx.Response(301, headers={"location": "/receipt"})
        return httpx.Response(200, text="<p>Молоко 650 тенге</p>" * 8)

    async with httpx.AsyncClient(transport=httpx.MockTransport(portal)) as http:
        data = await FiscalPageHandler().fetch(KZ_URL, http)

    assert requested == ["/t/", "/receipt"]
    assert data and data.items


async def test_fiscal_page_drops_oversized_response(fake_ai):
    from app.services.receipts.qr.fiscal_page import MAX_PAGE_BYTES

    def portal(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * (MAX_PAGE_BYTES + 1))

    async with httpx.AsyncClient(transport=httpx.MockTransport(portal)) as http:
        assert await FiscalPageHandler().fetch(KZ_URL, http) is None

    assert fake_ai.calls == []
