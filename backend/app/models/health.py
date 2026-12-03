"""Здоровье: профиль и цель по весу, дневник питания, журнал веса, мягкие советы по замене продуктов.

Эти данные личные: их видит только сам пользователь (не семья).
"""

import enum
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Enum, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin, utcnow


class Sex(enum.StrEnum):
    male = "male"
    female = "female"


class Activity(enum.StrEnum):
    sedentary = "sedentary"  # сидячая работа, без спорта
    light = "light"  # 1–3 тренировки в неделю
    moderate = "moderate"  # 3–5 тренировок
    active = "active"  # 6–7 тренировок
    very_active = "very_active"  # физическая работа + спорт


class WeightGoal(enum.StrEnum):
    lose = "lose"
    maintain = "maintain"
    gain = "gain"


class Meal(enum.StrEnum):
    breakfast = "breakfast"
    lunch = "lunch"
    dinner = "dinner"
    snack = "snack"


class HealthProfile(TimestampMixin, Base):
    __tablename__ = "health_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    sex: Mapped[Sex | None] = mapped_column(Enum(Sex, native_enum=False, length=10))
    birth_year: Mapped[int | None] = mapped_column(Integer)
    height_cm: Mapped[float | None] = mapped_column(Float)
    activity: Mapped[Activity] = mapped_column(Enum(Activity, native_enum=False, length=12), default=Activity.light)
    goal: Mapped[WeightGoal] = mapped_column(
        Enum(WeightGoal, native_enum=False, length=10), default=WeightGoal.maintain
    )
    target_weight_kg: Mapped[float | None] = mapped_column(Float)
    pace_kg_week: Mapped[float] = mapped_column(Float, default=0.5)
    tips_enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # мягкие советы о замене продуктов
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WeightEntry(Base):
    __tablename__ = "weight_entries"
    __table_args__ = (UniqueConstraint("user_id", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    weight_kg: Mapped[float] = mapped_column(Float)


class FoodSource(enum.StrEnum):
    product = "product"  # из купленного (КБЖУ товара)
    ai = "ai"  # оценка Claude по описанию или фото
    manual = "manual"


class FoodEntry(TimestampMixin, Base):
    __tablename__ = "food_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)  # местная дата приёма пищи
    meal: Mapped[Meal] = mapped_column(Enum(Meal, native_enum=False, length=10), default=Meal.snack)
    title: Mapped[str] = mapped_column(String(255))
    grams: Mapped[float | None] = mapped_column(Float)
    kcal: Mapped[float] = mapped_column(Float)
    protein_g: Mapped[float] = mapped_column(Float, default=0)
    fat_g: Mapped[float] = mapped_column(Float, default=0)
    carbs_g: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[FoodSource] = mapped_column(Enum(FoodSource, native_enum=False, length=10))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))


class SwapTipLog(Base):
    """Когда пользователю последний раз отправляли совет по категории — чтобы не надоедать."""

    __tablename__ = "swap_tip_log"
    __table_args__ = (UniqueConstraint("user_id", "topic"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(String(40))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
