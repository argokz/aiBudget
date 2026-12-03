"""Список покупок: сверка с чеком. Совпавшее — «запланировано» (и вычёркивается из списка),
остальное — «незапланированное», если семья ведёт список."""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, Receipt, ShoppingListItem

ACTIVE_DAYS = 30  # пункты старше месяца не считаем актуальным списком
_WORD = re.compile(r"[a-zа-яәғқңөұүһі]+")


def tokens(text: str) -> set[str]:
    text = text.lower().replace("ё", "е")
    return {w for w in _WORD.findall(text) if len(w) >= 3}


def _similar(a: str, b: str) -> bool:
    """Одно слово в разных формах: «яблоки» ~ «яблоко», «хлеб» ~ «хлебный»."""
    if a == b:
        return True
    common = 0
    for x, y in zip(a, b):
        if x != y:
            break
        common += 1
    shorter = min(len(a), len(b))
    if shorter == 3:  # «сок» ~ «соки», но «сыр» ≠ «сырок»
        return common == 3 and abs(len(a) - len(b)) <= 1
    # различаться может только окончание: 1 буква у коротких слов, 2 — у длинных
    return common >= 4 and common >= shorter - (2 if shorter >= 7 else 1)


def matches(list_title: str, candidates: list[str]) -> bool:
    wanted = tokens(list_title)
    if not wanted:
        return False
    have = set().union(*(tokens(c) for c in candidates if c))
    # самое длинное (обычно главное) слово из списка должно найтись в позиции чека
    key = max(wanted, key=len)
    return any(_similar(key, h) for h in have)


async def open_items(session: AsyncSession, household_id: int, now: datetime | None = None) -> list[ShoppingListItem]:
    now = now or datetime.now(UTC)
    return list(
        (
            await session.scalars(
                select(ShoppingListItem)
                .where(
                    ShoppingListItem.household_id == household_id,
                    ShoppingListItem.checked_at.is_(None),
                    ShoppingListItem.created_at >= now - timedelta(days=ACTIVE_DAYS),
                )
                .order_by(ShoppingListItem.id)
            )
        ).all()
    )


async def match_receipt(
    session: AsyncSession, receipt: Receipt, products: list[Product | None] | None = None
) -> None:
    """Проставляет planned у позиций чека и вычёркивает купленное из списка.

    products — товары позиций в том же порядке (у только что созданных позиций связь ещё не загружена)."""
    pending = await open_items(session, receipt.household_id)
    if not pending:
        for item in receipt.items:
            item.planned = None
        return
    now = datetime.now(UTC)
    matched: dict[int, ShoppingListItem] = {}
    for idx, item in enumerate(receipt.items):
        product = products[idx] if products is not None else item.product
        candidates = [item.raw_name]
        if product:
            candidates += [product.generic_name, product.name]
        hit = next((li for li in pending if matches(li.title, candidates)), None)
        if hit is None:
            hit = next((li for li in matched.values() if matches(li.title, candidates)), None)
        item.planned = hit is not None
        if hit is not None:
            item.is_impulse = False  # было в списке — значит, не спонтанно
            if hit.id not in matched:
                hit.checked_at = now
                hit.receipt_item_id = item.id
                matched[hit.id] = hit
                pending.remove(hit)
    await session.flush()
