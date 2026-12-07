"""ОФД «Казахтелеком» (consumer.oofd.kz): точный разбор JSON-API, реквизиты вместо смятого QR, TLS-цепочка."""

import json
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from app.models import ReceiptSource, ReceiptStatus, User
from app.services.accounts import create_household
from app.services.receipts.create import create_receipt
from app.services.receipts.pipeline import process_receipt
from app.services.receipts.qr.decode import decode_qr
from app.services.receipts.qr.http import fiscal_ssl_context
from app.services.receipts.qr.kz_oofd import (
    API_URL,
    KzOofdHandler,
    clean_address,
    clean_org,
    fetch_by_requisites,
    parse_qr,
    parse_ticket,
)
from app.services.receipts.qr.registry import fetch_from_qr
from tests.conftest import receipt_image

FIXTURES = Path(__file__).parent / "fixtures"
# Структура — как у реального ответа API (декабрь 2026), данные вымышленные.
SAMPLE = json.loads((FIXTURES / "oofd_ticket_sample.json").read_text())
QR = "http://consumer.oofd.kz?i=1234567890&f=000000000099&s=3081.00&t=20261130T184210"


def test_parse_qr():
    q = parse_qr(QR)
    assert q == {"i": "1234567890", "f": "000000000099", "s": "3081.00", "t": "20261130T184210"}
    assert parse_qr("https://consumer.oofd.kz/?i=1&f=2&s=3&t=4") is not None
    assert parse_qr("http://consumer.oofd.kz?i=1&f=2") is None  # неполный
    assert parse_qr("http://oofd.kz.evil.com?i=1&f=2&s=3&t=4") is None
    assert parse_qr("t=20261006T1712&s=1&fn=1&i=1&fp=1") is None


def test_clean_org_and_address():
    assert clean_org('"ТОВАРИЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ \\"ВЕСНА\\""') == (
        "ТОО «Весна»",
        "Весна",
    )
    assert clean_org("ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ ИВАНОВ И.И.") == ("ИП «Иванов И.И.»", "Иванов И.И.")
    assert clean_org("Magnum Cash&Carry") == ("Magnum Cash&Carry", "Magnum Cash&Carry")
    assert clean_org(None) == (None, None)
    assert (
        clean_address(
            "обл. Акмолинская, р-н Примерный,  обл. Акмолинская,  г. Кокшетау, ул. Садовая д. 7/2, н.п.3"
        )
        == "г. Кокшетау, ул. Садовая д. 7/2"
    )
    assert clean_address("г. Алматы, пр. Абая, 150") == "г. Алматы, пр. Абая, 150"


def test_parse_ticket_sample():
    d = parse_ticket(SAMPLE, parse_qr(QR))
    assert d.source == "qr" and d.country == "KZ" and d.currency == "KZT"
    assert d.store_name == "ТОО «Примерный Магазин»" and d.store_chain == "Примерный Магазин"
    assert d.tax_id == "000000000001" and d.address == "г. Караганда, ул. Примерная д. 1"
    assert d.purchased_at == datetime(2026, 11, 30, 18, 42, 10)  # местное время кассы
    assert d.total == Decimal("3081.0") and sum(i.total for i in d.items) == 3081
    apples = next(i for i in d.items if i.name.startswith("Яблоки"))
    assert (apples.quantity, apples.unit, apples.unit_price, apples.total) == (1.254, "kg", 790.0, 991.0)
    milk = next(i for i in d.items if i.name.startswith("Молоко"))
    assert (milk.quantity, milk.unit) == (2.0, "pcs")
    assert d.fiscal_id == "KZ-OOFD-000000000099-1234567890"
    assert "Кассир" not in json.dumps(d.raw, ensure_ascii=False)  # ФИО кассира не храним


def test_return_ticket_is_not_a_purchase():
    refund = json.loads(json.dumps(SAMPLE))
    refund["ticket"]["operationType"] = 3
    assert parse_ticket(refund, parse_qr(QR)) is None


def test_discount_reduces_item_total():
    t = json.loads(json.dumps(SAMPLE))
    t["ticket"]["items"][1]["discount"] = {"sum": 100.0}
    d = parse_ticket(t, parse_qr(QR))
    assert next(i for i in d.items if i.name.startswith("Молоко")).total == 1200.0


@respx.mock
async def test_handler_uses_json_api_without_ai(fake_ai):
    route = respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    async with httpx.AsyncClient() as http:
        data, used = await fetch_from_qr(["https://instagram.com/x", QR], http)
    assert used == QR and data.source == "qr" and len(data.items) == 5
    assert dict(route.calls[0].request.url.params) == {
        "f": "000000000099",
        "i": "1234567890",
        "s": "3081.00",
        "t": "20261130T184210",
    }
    assert fake_ai.calls == []  # без ИИ — бесплатно и точно


@respx.mock
async def test_ticket_not_found_falls_back():
    respx.get(API_URL).mock(return_value=httpx.Response(404, json={"code": "TICKET_NOT_FOUND"}))
    async with httpx.AsyncClient() as http:
        assert await KzOofdHandler().fetch(QR, http) is None


@respx.mock
async def test_fetch_by_requisites_minute_precision():
    route = respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    async with httpx.AsyncClient() as http:
        d = await fetch_by_requisites(
            "ФП 1234567890", "000000000099", Decimal("3081"), datetime(2026, 11, 30, 18, 42), http
        )
        assert await fetch_by_requisites(None, "1", 1, datetime.now(), http) is None
    assert d.source == "ofd" and len(d.items) == 5
    assert route.calls[0].request.url.params["t"] == "20261130T1842"
    assert route.calls[0].request.url.params["s"] == "3081.00"


async def _family(session):
    user = User(name="Айгерим")
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    return user, household


@respx.mock
async def test_pipeline_photo_with_oofd_qr(session, fake_ai):
    respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image(QR))
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.done, (r.error, r.review_note)
    assert r.source == ReceiptSource.qr and r.total == Decimal("3081.00")
    assert len(r.items) == 5 and r.store.tax_id == "000000000001"
    assert "ReceiptExtraction" not in fake_ai.calls  # фото не распознавали — данные из ОФД


@respx.mock
@pytest.mark.parametrize("readable_items", [True, False])
async def test_pipeline_crumpled_qr_uses_printed_requisites(session, fake_ai, readable_items):
    """QR не читается: Claude переписывает реквизиты с бумаги, а позиции берём точные из ОФД."""
    respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    fake_ai.extraction = fake_ai.extraction.model_copy(
        update={
            "fiscal_id": "1234567890",
            "kkm_code": "000000000099",
            "items": fake_ai.extraction.items if readable_items else [],
            "ofd_operator": "Казахтелеком",
            "total": 3081.0,
            "purchased_at": "2026-11-30T18:42:00",
        }
    )
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.done, (r.error, r.review_note)
    assert r.source == ReceiptSource.ofd
    assert "Молоко 3,2% 1л" in [i.raw_name for i in r.items]  # позиции из ОФД, а не с фото


async def test_other_ofd_operator_is_not_queried(session, fake_ai):
    fake_ai.extraction = fake_ai.extraction.model_copy(
        update={"fiscal_id": "1", "kkm_code": "2", "ofd_operator": "Kaspi"}
    )
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    with respx.mock(assert_all_called=False) as mock:
        api = mock.get(API_URL)
        r = await process_receipt(session, r.id)
    assert not api.called and r.source == ReceiptSource.vision


def test_tls_context_has_oofd_intermediate():
    """consumer.oofd.kz отдаёт неполную цепочку — промежуточный сертификат должен быть в контексте."""
    subjects = [dict(x[0] for x in c["subject"]).get("commonName") for c in fiscal_ssl_context().get_ca_certs()]
    assert "GoGetSSL RSA DV SSL CA 2" in subjects


# ---------------- Реальные данные: только локально (в git не попадают) ----------------

PRIVATE = FIXTURES / "private"


@pytest.mark.skipif(not (PRIVATE / "oofd_ticket.json").exists(), reason="нет локальных реальных чеков")
def test_real_receipt_local():
    qr_texts = decode_qr((PRIVATE / "receipt_optima_2.jpg").read_bytes())
    assert len(qr_texts) == 1 and parse_qr(qr_texts[0]) is not None
    d = parse_ticket(json.loads((PRIVATE / "oofd_ticket.json").read_text()), parse_qr(qr_texts[0]))
    assert len(d.items) == 9 and sum(i.total for i in d.items) == float(d.total)
    assert [i.unit for i in d.items].count("kg") == 4


@pytest.mark.skipif(os.environ.get("LIVE_OFD") != "1", reason="живой запрос к consumer.oofd.kz: LIVE_OFD=1")
async def test_live_tls_to_oofd():
    from app.services.receipts.qr.http import fiscal_http_client

    async with fiscal_http_client() as http:
        resp = await http.get(API_URL, params={"f": "0", "i": "0", "s": "1.00", "t": "20260101T0000"})
    assert resp.status_code > 0  # главное — TLS-рукопожатие прошло (на фиктивный чек сервер отвечает 4xx/5xx)


def test_discount_row_and_unit_codes():
    """Скидка отдельной строкой (itemType 5) относится к товару перед ней; кг — по коду ОКЕИ 166."""
    t = json.loads(json.dumps(SAMPLE))
    items = t["ticket"]["items"]
    first = next(i for i in items if i.get("itemType", 1) == 1)
    first["commodity"]["quantity"] = 1.0
    first["commodity"]["measureUnitCode"] = "166"
    pos = items.index(first)
    items.insert(pos + 1, {"itemType": 5, "discount": {"discount": True, "name": "DISCOUNT", "sum": 0.63}})
    d = parse_ticket(t, parse_qr(QR))
    plain = parse_ticket(SAMPLE, parse_qr(QR))
    assert d.items[0].unit == "kg"  # ровно 1,000 кг — всё равно весовой товар
    assert round(d.items[0].total, 2) == round(plain.items[0].total - 0.63, 2)
    assert len(d.items) == len(plain.items)


@pytest.mark.skipif(not (PRIVATE / "oofd_ticket_2.json").exists(), reason="нет локальных реальных чеков")
def test_real_receipt_with_total_discount_local():
    payload = json.loads((PRIVATE / "oofd_ticket_2.json").read_text())
    d = parse_ticket(payload, {"f": "x", "i": "y", "s": "0", "t": "z"})
    assert len(d.items) == 11 and sum(Decimal(str(i.total)) for i in d.items) == d.total
    assert [i.unit for i in d.items].count("kg") == 10
