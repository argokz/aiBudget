"""Бюджеты (лимиты по категориям), копилки (цели накоплений) и список желаний с «правилом остывания»."""

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Enum, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin
from app.models.catalog import Category


class Budget(TimestampMixin, Base):
    """Месячный лимит. category_id = NULL — лимит на все расходы семьи."""

    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("household_id", "category_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    monthly_limit: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    category: Mapped[Category | None] = relationship(lazy="selectin")


class BudgetAlert(Base):
    """Отправленные предупреждения, чтобы не слать одно и то же дважды за месяц."""

    __tablename__ = "budget_alerts"
    __table_args__ = (UniqueConstraint("budget_id", "period", "threshold"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    budget_id: Mapped[int] = mapped_column(ForeignKey("budgets.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(7))  # 2026-12
    threshold: Mapped[int] = mapped_column(Integer)  # 80 | 100


class SavingsGoal(TimestampMixin, Base):
    __tablename__ = "savings_goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    emoji: Mapped[str] = mapped_column(String(8), default="🎯")
    target_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    deadline: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    achieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived: Mapped[bool] = mapped_column(default=False)

    contributions: Mapped[list["GoalContribution"]] = relationship(
        back_populates="goal", cascade="all, delete-orphan", lazy="selectin", order_by="GoalContribution.id"
    )


class ContributionSource(enum.StrEnum):
    manual = "manual"
    wishlist = "wishlist"  # отказ от покупки из списка желаний
    leftover = "leftover"  # остаток лимита за месяц


class GoalContribution(TimestampMixin, Base):
    __tablename__ = "goal_contributions"

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("savings_goals.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # отрицательная — снятие
    source: Mapped[ContributionSource] = mapped_column(
        Enum(ContributionSource, native_enum=False, length=10), default=ContributionSource.manual
    )
    note: Mapped[str | None] = mapped_column(String(255))
    period: Mapped[str | None] = mapped_column(String(7))  # для source=leftover: за какой месяц остаток

    goal: Mapped[SavingsGoal] = relationship(back_populates="contributions")


class WishDecision(enum.StrEnum):
    bought = "bought"
    refused = "refused"


class WishlistItem(TimestampMixin, Base):
    """«Хочу купить»: покупка ждёт 24/72 часа, отказ можно отправить в копилку."""

    __tablename__ = "wishlist_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(255))
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    cool_off_hours: Mapped[int] = mapped_column(Integer, default=24)
    decision: Mapped[WishDecision | None] = mapped_column(Enum(WishDecision, native_enum=False, length=10))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("savings_goals.id", ondelete="SET NULL"))


class ShoppingListItem(TimestampMixin, Base):
    """Общий список покупок семьи. Позиции чека, совпавшие со списком, — «запланированные»."""

    __tablename__ = "shopping_list_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receipt_item_id: Mapped[int | None] = mapped_column(ForeignKey("receipt_items.id", ondelete="SET NULL"))


class Report(TimestampMixin, Base):
    """Сохранённые отчёты (еженедельный ИИ-отчёт)."""

    __tablename__ = "reports"
    __table_args__ = (UniqueConstraint("household_id", "kind", "period_start"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="weekly")
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)  # не включительно
    data: Mapped[dict] = mapped_column(JSON)
    ai: Mapped[bool] = mapped_column(default=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
