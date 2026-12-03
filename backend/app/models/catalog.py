"""Справочники: категории, магазины, канонические товары, наблюдения цен."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin, utcnow


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    name_ru: Mapped[str] = mapped_column(String(120))
    name_kk: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    is_food: Mapped[bool] = mapped_column(Boolean, default=False)
    # Категории, покупки в которых часто бывают спонтанными (сладости, снеки, алкоголь…)
    impulse_prone: Mapped[bool] = mapped_column(Boolean, default=False)


class Store(TimestampMixin, Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    chain: Mapped[str | None] = mapped_column(String(120), index=True)
    name: Mapped[str] = mapped_column(String(255))
    tax_id: Mapped[str | None] = mapped_column(String(32), index=True)  # БИН/ИНН/СТИР
    address: Mapped[str | None] = mapped_column(String(500))
    country: Mapped[str | None] = mapped_column(String(2))
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)


class Product(TimestampMixin, Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)  # «молоко 3.2% 1 л»
    generic_name: Mapped[str] = mapped_column(String(120), index=True)  # «молоко»
    brand: Mapped[str | None] = mapped_column(String(120))
    barcode: Mapped[str | None] = mapped_column(String(32), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    is_food: Mapped[bool] = mapped_column(Boolean, default=False)
    net_weight_g: Mapped[float | None] = mapped_column(Float)  # масса/объём одной единицы
    kcal_100g: Mapped[float | None] = mapped_column(Float)
    protein_100g: Mapped[float | None] = mapped_column(Float)
    fat_100g: Mapped[float | None] = mapped_column(Float)
    carbs_100g: Mapped[float | None] = mapped_column(Float)
    sugar_100g: Mapped[float | None] = mapped_column(Float)
    health_score: Mapped[int | None] = mapped_column(Integer)  # 1 (вредно) … 5 (полезно)
    unhealthy_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    nutrition_source: Mapped[str | None] = mapped_column(String(20))  # off | ai | manual


class ProductAlias(Base):
    """Кэш соответствия «строка из чека» → товар, чтобы не звать ИИ повторно."""

    __tablename__ = "product_aliases"
    __table_args__ = (UniqueConstraint("raw_name_norm", "chain_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    raw_name_norm: Mapped[str] = mapped_column(String(255))
    chain_key: Mapped[str] = mapped_column(String(120), default="")
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))


class PriceObservation(Base):
    __tablename__ = "price_observations"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id", ondelete="CASCADE"), index=True)
    # Нужен только для подсчёта числа разных хозяйств (анонимность); наружу не отдаётся.
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    receipt_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("receipt_items.id", ondelete="CASCADE"), unique=True
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
