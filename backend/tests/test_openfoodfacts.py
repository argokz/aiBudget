"""Open Food Facts: КБЖУ по штрихкоду и один товар для одного штрихкода в разных магазинах."""

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.config import get_settings
from app.models import Product, User
from app.schemas.extraction import ExtractedItem
from app.services.accounts import create_household
from app.services.nutrition.openfoodfacts import API, lookup, parse_quantity_g, valid_gtin
from app.services.receipts.create import create_receipt
from app.services.receipts.pipeline import process_receipt
from tests.conftest import receipt_image

CHOCO = "4870036001205"
OFF_CHOCO = {
    "status": 1,
    "code": CHOCO,
    "product": {
        "product_name": "Шоколад Казахстанский",
        "brands": "Rahat",
        "quantity": "100 g",
        "nutriscore_grade": "e",
        "nova_group": 4,
        "nutriments": {
            "energy-kcal_100g": 532.7,
            "proteins_100g": 6.3,
            "fat_100g": 33.4,
            "carbohydrates_100g": 52.7,
            "sugars_100g": 47,
        },
    },
}


@pytest.fixture
def off_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "openfoodfacts_enabled", True)


def test_valid_gtin():
    assert valid_gtin(CHOCO) and valid_gtin("4607065001445") and valid_gtin("96385074")
    assert not valid_gtin("2106172")  # внутренний код магазина
    assert not valid_gtin("4870036001206")  # неверная контрольная цифра
    assert not valid_gtin(None) and not valid_gtin("48700360012ab")


def test_parse_quantity():
    assert parse_quantity_g("100 g") == 100
    assert parse_quantity_g("50гр") == 50
    assert parse_quantity_g("0,9 л") == 900
    assert parse_quantity_g("1 kg") == 1000
    assert parse_quantity_g("6 x") is None


@respx.mock
async def test_lookup(off_on):
    respx.get(API.format(code=CHOCO)).mock(return_value=httpx.Response(200, json=OFF_CHOCO))
    respx.get(API.format(code="4607065001445")).mock(return_value=httpx.Response(200, json={"status": 0}))
    async with httpx.AsyncClient() as http:
        p = await lookup(CHOCO, http)
        assert await lookup("4607065001445", http) is None
        assert await lookup("2106172", http) is None  # без запроса
    assert (p.kcal, p.protein, p.fat, p.carbs, p.net_weight_g) == (532.7, 6.3, 33.4, 52.7, 100)
    assert p.health_score == 1 and set(p.reasons) == {"ultra_processed", "sugar"} and p.brand == "Rahat"


async def test_lookup_disabled_makes_no_request():
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(API.format(code=CHOCO))
        async with httpx.AsyncClient() as http:
            assert await lookup(CHOCO, http) is None
    assert not route.called


async def _family(session, name="Семья"):
    user = User(name=name)
    session.add(user)
    await session.flush()
    household = await create_household(session, user, name)
    await session.commit()
    return user, household


@respx.mock
async def test_pipeline_uses_off_nutrition_and_reuses_barcode(session, fake_ai, off_on):
    off = respx.get(API.format(code=CHOCO)).mock(return_value=httpx.Response(200, json=OFF_CHOCO))
    items = list(fake_ai.extraction.items)
    items[2] = ExtractedItem(name="ШОКОЛАД ALPEN GOLD 85Г", quantity=2, unit="pcs", unit_price=500, total=1000,
                             barcode=CHOCO)
    fake_ai.extraction = fake_ai.extraction.model_copy(update={"items": items})
    user, household = await _family(session)

    r = await create_receipt(session, household.id, user.id, image=receipt_image())
    r = await process_receipt(session, r.id)
    choc = next(i for i in r.items if "ШОКОЛАД" in i.raw_name)
    assert choc.product.nutrition_source == "off" and choc.product.kcal_100g == 532.7
    assert choc.product.net_weight_g == 100 and choc.product.barcode == CHOCO
    assert off.call_count == 1

    # тот же штрихкод в другом магазине и под другим названием → тот же товар, без Claude
    calls_before = fake_ai.calls.count("ClassificationResult")
    fake_ai.extraction = fake_ai.extraction.model_copy(update={
        "store_chain": "Small", "tax_id": "051140002271", "fiscal_id": "FP-OTHER",
        "items": [ExtractedItem(name="ШОК.КАЗАХСТАНСКИЙ 100Г РАХАТ", quantity=1, unit="pcs", unit_price=799,
                                total=799, barcode=CHOCO)],
        "total": 799.0,
    })
    r2 = await create_receipt(session, household.id, user.id, image=receipt_image())
    r2 = await process_receipt(session, r2.id)
    assert r2.items[0].product_id == choc.product_id
    assert fake_ai.calls.count("ClassificationResult") == calls_before
    assert await session.scalar(select(func.count(Product.id)).where(Product.barcode == CHOCO)) == 1
