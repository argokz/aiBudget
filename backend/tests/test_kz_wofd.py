"""WOFD (ТОО «Smartcontract», кассы Webkassa): чек из открытого API в виде напечатанных строк."""

import json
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
from app.services.receipts.qr import kz_oofd
from app.services.receipts.qr.decode import decode_qr
from app.services.receipts.qr.kz_wofd import (
    API_URL,
    clean_org,
    fetch_by_requisites,
    looks_like_wofd,
    parse_qr,
    parse_ticket,
)
from app.services.receipts.qr.registry import fetch_from_qr, is_fiscal_qr
from tests.conftest import receipt_image

FIXTURES = Path(__file__).parent / "fixtures"
# Строки — как у реального ответа API (декабрь 2026), данные вымышленные.
SAMPLE = json.loads((FIXTURES / "wofd_ticket_sample.json").read_text())
QR = "http://consumer.wofd.kz?i=9876543210&f=000000000088&s=4315.00&t=20261130T184210"


def test_parse_qr_and_registry():
    assert parse_qr(QR) == {"i": "9876543210", "f": "000000000088", "s": "4315.00", "t": "20261130T184210"}
    assert parse_qr("https://consumer.oofd.kz/?i=1&f=2&s=3&t=4") is None
    assert parse_qr("https://consumer.wofd.kz/?i=1") is None
    assert is_fiscal_qr(QR)
    assert clean_org("TOO «ABC MARKET»") == ("ТОО «ABC MARKET»", "ABC MARKET")
    assert looks_like_wofd('ТОО "Smartcontract" (WOFD)') and not looks_like_wofd("Казахтелеком")


def test_parse_ticket_text():
    d = parse_ticket(SAMPLE, parse_qr(QR))
    assert d.store_name == "ТОО «ВЕСНА МАРКЕТ»" and d.tax_id == "000000000002"
    assert d.purchased_at == datetime(2026, 11, 30, 18, 42, 10) and d.total == Decimal("4315.00")
    assert d.address == "г.Астана, ул. Тестовая, д. 1"
    assert [(i.name, i.quantity, i.unit, i.total) for i in d.items] == [
        ("Торт медовый", 1.0, "pcs", 2500.0),
        ("Яблоки Апорт весовые очень длинное название для переноса строки", 0.75, "kg", 600.0),
        ("Молоко 3,2% 1 л", 2.0, "pcs", 1200.0),  # скидка 100 ₸ отнесена к позиции над ней
        ("Пакет", 1.0, "pcs", 15.0),
    ]
    assert sum(Decimal(str(i.total)) for i in d.items) == d.total
    assert "ТЕСТОВ" not in json.dumps(d.model_dump(mode="json"), ensure_ascii=False)  # кассира не храним


def test_refund_and_not_found_are_skipped():
    refund = json.loads(json.dumps(SAMPLE))
    refund["ticket"][3]["text"] = "Сатуды қайтару/Возврат продажи"
    assert parse_ticket(refund, parse_qr(QR)) is None
    assert parse_ticket({"found": 0, "ticket": None}, parse_qr(QR)) is None


@respx.mock
async def test_handler_queries_api_by_rnm_and_fp(fake_ai):
    route = respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    async with httpx.AsyncClient() as http:
        data, text = await fetch_from_qr([QR], http)
    assert text == QR and data.source == "qr" and len(data.items) == 4
    params = dict(route.calls[0].request.url.params)
    assert params == {"registrationNumber": "000000000088", "ticketNumber": "9876543210", "ticketDate": "2026-11-30"}
    assert fake_ai.calls == []


@respx.mock
async def test_fetch_by_requisites():
    respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    async with httpx.AsyncClient() as http:
        d = await fetch_by_requisites("ФП 9876543210", "000000000088", datetime(2026, 11, 30, 18, 42), http)
        assert d.source == "ofd" and d.total == Decimal("4315.00")
        assert await fetch_by_requisites("9876543210", "SWK00000000", None, http) is None  # нужен РНМ, не ЗНМ


async def _family(session):
    user = User(email="w@example.com", name="Тест")
    session.add(user)
    await session.flush()
    household = await create_household(session, user, "Семья")
    await session.commit()
    return user, household


@respx.mock
async def test_pipeline_photo_with_wofd_qr(session, fake_ai):
    respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image(QR))
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.done, (r.error, r.review_note)
    assert r.source == ReceiptSource.qr and r.total == Decimal("4315.00") and len(r.items) == 4
    assert "ReceiptExtraction" not in fake_ai.calls


@respx.mock
async def test_pipeline_unreadable_qr_uses_wofd_requisites(session, fake_ai):
    """QR не прочитался: Claude переписывает РНМ и ФП, ОФД WOFD — точный чек; Казахтелеком не трогаем."""
    respx.get(API_URL).mock(return_value=httpx.Response(200, json=SAMPLE))
    oofd = respx.get(kz_oofd.API_URL)
    fake_ai.extraction = fake_ai.extraction.model_copy(update={
        "fiscal_id": "9876543210", "kkm_code": "000000000088", "ofd_operator": 'ТОО "Smartcontract" (WOFD)',
        "total": 4315.0, "purchased_at": "2026-11-30T18:42:00",
    })
    user, household = await _family(session)
    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    assert r.status == ReceiptStatus.done, (r.error, r.review_note)
    assert r.source == ReceiptSource.ofd and "Торт медовый" in [i.raw_name for i in r.items]
    assert not oofd.called


# ---------------- Реальные данные: только локально (в git не попадают) ----------------

PRIVATE = FIXTURES / "private"


@pytest.mark.skipif(not (PRIVATE / "wofd_ticket_1.json").exists(), reason="нет локальных реальных чеков")
def test_real_wofd_receipt_local():
    [qr] = decode_qr((PRIVATE / "receipt_wofd_1.jpg").read_bytes())
    d = parse_ticket(json.loads((PRIVATE / "wofd_ticket_1.json").read_text()), parse_qr(qr))
    assert len(d.items) == 2 and sum(Decimal(str(i.total)) for i in d.items) == d.total
    assert d.address and d.address.startswith("г.") and d.tax_id
