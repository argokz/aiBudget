"""Схемы данных чека. Используются как structured output для Claude и как общий формат
для всех источников (QR-провайдеры, фото)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class ExtractedItem(BaseModel):
    name: str = Field(description="Название позиции ровно как в чеке")
    quantity: float = Field(description="Количество; для весового товара — вес в кг")
    unit: Literal["pcs", "kg", "l"] = Field(description="pcs — штуки, kg — весовой, l — литры")
    unit_price: float | None = Field(description="Цена за единицу; null если не указана")
    total: float = Field(description="Итоговая стоимость позиции с учётом скидки")
    barcode: str | None = Field(default=None, description="Штрихкод/GTIN, если напечатан")


class ReceiptExtraction(BaseModel):
    is_receipt: bool = Field(description="false, если на изображении/странице нет чека покупки (фискального или нефискального)")
    store_name: str | None = Field(description="Название магазина или организации")
    store_chain: str | None = Field(description="Торговая сеть (Magnum, Small, Пятёрочка…), если узнаваема")
    tax_id: str | None = Field(description="БИН/ИИН/ИНН/СТИР продавца, только цифры")
    address: str | None = Field(description="Адрес торговой точки, как в чеке")
    country: str | None = Field(description="Код страны ISO 3166-1 alpha-2 (KZ, UZ, RU, KG…)")
    currency: str | None = Field(description="Код валюты ISO 4217 (KZT, UZS, RUB, KGS…)")
    purchased_at: str | None = Field(description="Дата и время покупки в ISO 8601, например 2026-11-30T18:42:00")
    total: float | None = Field(description="Итоговая сумма к оплате")
    fiscal_id: str | None = Field(description="Фискальный признак (ФП / Фиск. признак), только цифры, если есть")
    kkm_code: str | None = Field(
        default=None,
        description="Регистрационный номер кассы: «Код ККМ КГД», «РНМ», «ЗНМ» — только цифры, если напечатан",
    )
    ofd_operator: str | None = Field(
        default=None, description="Оператор фискальных данных (ОФД), если напечатан (например «Казахтелеком», «Smartcontract (WOFD)», «Kaspi»)"
    )
    items: list[ExtractedItem]


class ReceiptData(BaseModel):
    """Нормализованный результат из любого источника."""

    source: Literal["qr", "qr_ai", "ofd", "vision"]
    store_name: str | None = None
    store_chain: str | None = None
    tax_id: str | None = None
    address: str | None = None
    country: str | None = None
    currency: str | None = None
    purchased_at: datetime | None = None
    total: Decimal | None = None
    fiscal_id: str | None = None
    items: list[ExtractedItem] = []
    raw: dict = {}


class ItemClassification(BaseModel):
    index: int = Field(description="Индекс позиции из входного списка")
    product_name: str = Field(description="Канонизированное название без мусора кассы, по-русски: «Молоко 3.2% 1 л»")
    generic_name: str = Field(description="Общее название товара в единственном числе, по-русски, строчными: «молоко»")
    brand: str | None
    category: str = Field(description="slug категории строго из списка")
    is_food: bool
    net_weight_g: float | None = Field(description="Масса/объём одной единицы в граммах/мл, если понятно")
    kcal_100g: float | None = Field(description="Калорийность на 100 г, только для еды")
    protein_100g: float | None
    fat_100g: float | None
    carbs_100g: float | None
    sugar_100g: float | None
    health_score: int | None = Field(description="Для еды: 1 — очень вредно … 5 — очень полезно")
    unhealthy_reasons: list[str] = Field(
        description="Для еды: причины вредности, из набора: sugar, trans_fat, ultra_processed, high_salt, alcohol, fried"
    )


class ClassificationResult(BaseModel):
    items: list[ItemClassification]
