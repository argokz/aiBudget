import enum
from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin
from app.models.catalog import Category, Product, Store


class ReceiptSource(enum.StrEnum):
    qr = "qr"  # данные получены с фискального портала по QR
    qr_ai = "qr_ai"  # страница фискального портала разобрана ИИ
    ofd = "ofd"  # QR не прочитался, но по напечатанным реквизитам чек получен из ОФД
    vision = "vision"  # фото распознано ИИ
    manual = "manual"


class ReceiptStatus(enum.StrEnum):
    processing = "processing"
    done = "done"
    needs_review = "needs_review"  # сумма позиций не сходится с итогом и т.п.
    failed = "failed"


class Receipt(TimestampMixin, Base):
    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id"))
    purchased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="KZT")
    country: Mapped[str | None] = mapped_column(String(2))
    source: Mapped[ReceiptSource | None] = mapped_column(Enum(ReceiptSource, native_enum=False, length=10))
    status: Mapped[ReceiptStatus] = mapped_column(
        Enum(ReceiptStatus, native_enum=False, length=15), default=ReceiptStatus.processing
    )
    qr_text: Mapped[str | None] = mapped_column(Text)
    fiscal_id: Mapped[str | None] = mapped_column(String(120), index=True)  # для поиска дублей
    image_path: Mapped[str | None] = mapped_column(String(500))
    raw: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    review_note: Mapped[str | None] = mapped_column(Text)
    device_lat: Mapped[float | None] = mapped_column(Float)
    device_lon: Mapped[float | None] = mapped_column(Float)

    store: Mapped[Store | None] = relationship(lazy="selectin")
    items: Mapped[list["ReceiptItem"]] = relationship(
        back_populates="receipt",
        cascade="all, delete-orphan",
        order_by="ReceiptItem.position",
        lazy="selectin",
    )


class ReceiptItem(Base):
    __tablename__ = "receipt_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    raw_name: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal(1))
    unit: Mapped[str] = mapped_column(String(10), default="pcs")  # pcs | kg | l
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), index=True)
    is_impulse: Mapped[bool] = mapped_column(Boolean, default=False)
    # True — было в списке покупок; False — список вели, а этого в нём не было; None — списка не было
    planned: Mapped[bool | None] = mapped_column(Boolean)
    category_overridden: Mapped[bool] = mapped_column(Boolean, default=False)

    receipt: Mapped[Receipt] = relationship(back_populates="items")
    product: Mapped[Product | None] = relationship(lazy="selectin")
    category: Mapped[Category | None] = relationship(lazy="selectin")
