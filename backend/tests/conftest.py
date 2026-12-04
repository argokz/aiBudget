import io
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="aibudget-test-"))
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    STORAGE_DIR=str(_tmp / "receipts"),
    GEOCODER="none",
    REDIS_URL="",
    JWT_SECRET="test-secret-test-secret-test-secret-42",
    TELEGRAM_BOT_TOKEN="123456:TEST",
    TELEGRAM_BOT_USERNAME="aibudget_test_bot",
    ANTHROPIC_API_KEY="test",
    OPENFOODFACTS_ENABLED="false",  # без сети в тестах; где нужно — включается и мокается
)

import pytest  # noqa: E402
import zxingcpp  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.schemas.extraction import (  # noqa: E402
    ClassificationResult,
    ExtractedItem,
    ItemClassification,
    ReceiptExtraction,
)
from app.services.ai import client as ai_client  # noqa: E402
from app.services.categories import seed_categories  # noqa: E402


@pytest.fixture(autouse=True)
async def db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        await seed_categories(session)
    yield
    await engine.dispose()


@pytest.fixture
async def session():
    async with SessionLocal() as s:
        yield s


def receipt_image(qr_text: str | None = None) -> bytes:
    """Картинка «чека» (белый лист с текстом и, при необходимости, QR-кодом)."""
    canvas = Image.new("RGB", (800, 1200), "white")
    ImageDraw.Draw(canvas).text((50, 50), "MAGNUM CASH&CARRY", fill="black")
    if qr_text:
        img = zxingcpp.create_barcode(qr_text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=6)
        h, w = img.shape
        canvas.paste(Image.frombytes("L", (w, h), bytes(memoryview(img))), (200, 700))
    buf = io.BytesIO()
    canvas.save(buf, "JPEG")
    return buf.getvalue()


MAGNUM = ReceiptExtraction(
    is_receipt=True,
    store_name="ТОО Magnum Cash&Carry",
    store_chain="Magnum",
    tax_id="000740001307",
    address="г. Алматы, пр. Абая, 150",
    country="KZ",
    currency="KZT",
    purchased_at="2026-11-30T18:42:00",
    total=4370.0,
    fiscal_id="FP-111",
    items=[
        ExtractedItem(name="МОЛОКО ПРОСТОКВАШИНО 3.2% 1Л", quantity=2, unit="pcs", unit_price=650, total=1300),
        ExtractedItem(name="ХЛЕБ БАТОН НАРЕЗНОЙ", quantity=1, unit="pcs", unit_price=270, total=270),
        ExtractedItem(name="ШОКОЛАД ALPEN GOLD 85Г", quantity=2, unit="pcs", unit_price=500, total=1000),
        ExtractedItem(name="ФИЛЕ КУРИНОЕ ОХЛ", quantity=0.9, unit="kg", unit_price=2000, total=1800),
    ],
)

CLASSIFY = {
    "молоко": ("Молоко Простоквашино 3.2% 1 л", "молоко", "food.dairy", 1000, 58, 3, 3.2, 4.7, 4.7, 4, []),
    "хлеб": ("Батон нарезной", "батон", "food.bakery", 400, 260, 7.5, 3, 51, 4, 3, []),
    "шоколад": ("Шоколад Alpen Gold 85 г", "шоколад молочный", "food.sweets", 85, 540, 6, 30, 58, 52, 1,
                ["sugar", "ultra_processed"]),
    "филе": ("Филе куриное охлаждённое", "куриное филе", "food.meat", None, 110, 23, 1.2, 0, 0, 5, []),
}


class FakeAI:
    """Подмена Claude: детерминированные ответы, счётчик вызовов."""

    def __init__(self):
        self.calls: list[str] = []
        self.extraction: ReceiptExtraction = MAGNUM.model_copy(deep=True)
        self.report_inputs: list = []
        self.report_error: Exception | None = None
        self.food_inputs: list = []
        self.recipe_inputs: list = []

    async def parse(self, output, content, **kwargs):
        self.calls.append(output.__name__)
        if output is ReceiptExtraction:
            return self.extraction.model_copy(deep=True)
        if output is ClassificationResult:
            import json

            text = content if isinstance(content, str) else content[0]["text"]
            items = json.loads(text.split("Позиции:\n", 1)[1])
            result = []
            for it in items:
                key = next((k for k in CLASSIFY if k in it["name"].lower()), None)
                if key is None:
                    result.append(ItemClassification(
                        index=it["index"], product_name=it["name"], generic_name=it["name"].lower(), brand=None,
                        category="other", is_food=False, net_weight_g=None, kcal_100g=None, protein_100g=None,
                        fat_100g=None, carbs_100g=None, sugar_100g=None, health_score=None, unhealthy_reasons=[],
                    ))
                    continue
                name, generic, cat, w, kcal, p, f, c, s, hs, bad = CLASSIFY[key]
                result.append(ItemClassification(
                    index=it["index"], product_name=name, generic_name=generic, brand=None, category=cat,
                    is_food=True, net_weight_g=w, kcal_100g=kcal, protein_100g=p, fat_100g=f, carbs_100g=c,
                    sugar_100g=s, health_score=hs, unhealthy_reasons=bad,
                ))
            return ClassificationResult(items=result)
        if output.__name__ == "WeeklyReportAI":
            self.report_inputs.append(content)
            if self.report_error:
                raise self.report_error
            return output(
                headline="Неделя прошла ровно",
                summary="Траты в пределах обычного.",
                insights=[{"title": "Сладкое", "text": "Попробуйте покупать реже.", "saving": 3000}],
                tip="Составляйте список перед магазином.",
            )
        if output.__name__ == "FoodEstimate":
            self.food_inputs.append(content)
            return output(
                is_food=True,
                items=[
                    {"title": "Плов", "grams": 350, "kcal": 600, "protein_g": 20, "fat_g": 25, "carbs_g": 70},
                    {"title": "Чай с сахаром", "grams": 250, "kcal": 40, "protein_g": 0, "fat_g": 0, "carbs_g": 10},
                ],
                confidence="medium",
                note="Порция — обычная тарелка",
            )
        if output.__name__ == "RecipesResult":
            self.recipe_inputs.append(content)
            return output(recipes=[{
                "title": "Курица с гречкой", "minutes": 40, "servings": 4, "kcal_per_serving": 450,
                "protein_g": 35, "fat_g": 12, "carbs_g": 45, "uses": ["куриное филе", "молоко"],
                "need_to_buy": ["лук"], "steps": ["Отварить гречку", "Потушить курицу"],
                "healthy_note": "Много белка и клетчатки",
            }])
        raise AssertionError(f"unexpected output {output}")


@pytest.fixture
def fake_ai(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(ai_client, "parse", fake.parse)
    return fake
