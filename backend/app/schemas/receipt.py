from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PlainSerializer

from app.i18n import localize_text, request_lang
from app.models import ReceiptSource, ReceiptStatus
from app.services.tz import as_utc

# Время всегда отдаём с поясом (UTC), даже если БД вернула наивное значение.
UtcDatetime = Annotated[datetime, AfterValidator(as_utc)]
# Причина ошибки / пометка «проверьте» хранятся по-русски и переводятся на язык запроса при отдаче.
LocalizedText = Annotated[str | None, PlainSerializer(lambda v: localize_text(request_lang.get(), v))]


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    parent_id: int | None
    name_ru: str
    name_kk: str
    name_en: str
    is_food: bool


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    generic_name: str
    brand: str | None
    is_food: bool
    net_weight_g: float | None
    kcal_100g: float | None
    protein_100g: float | None
    fat_100g: float | None
    carbs_100g: float | None
    health_score: int | None
    unhealthy_reasons: list[str]


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    chain: str | None
    address: str | None
    lat: float | None
    lon: float | None


class ReceiptItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    raw_name: str
    quantity: Decimal
    unit: str
    unit_price: Decimal | None
    total: Decimal
    category_id: int | None
    is_impulse: bool
    planned: bool | None = None
    product: ProductOut | None


class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    household_id: int
    user_id: int | None
    status: ReceiptStatus
    source: ReceiptSource | None
    purchased_at: UtcDatetime | None
    total: Decimal | None
    currency: str
    country: str | None
    store: StoreOut | None
    error: LocalizedText
    review_note: LocalizedText
    created_at: UtcDatetime
    items: list[ReceiptItemOut] = []
    tips: list[str] = []  # мягкие советы «чем заменить» для вредных покупок


class ReceiptListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: ReceiptStatus
    purchased_at: UtcDatetime | None
    total: Decimal | None
    currency: str
    store: StoreOut | None
    user_id: int | None
    created_at: UtcDatetime


class ItemUpdate(BaseModel):
    raw_name: str | None = Field(default=None, max_length=500)
    quantity: Decimal | None = Field(default=None, gt=0)
    total: Decimal | None = Field(default=None, ge=0)
    category_id: int | None = None
    is_impulse: bool | None = None


class ReceiptQrIn(BaseModel):
    qr_text: str = Field(min_length=5, max_length=2000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
