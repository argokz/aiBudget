"""Мягкие советы «чем заменить» для вредных покупок.

Без ИИ (быстро и бесплатно): правила по категориям и «причинам вредности» товара.
Тон — заботливый, без запретов. В Telegram — не чаще раза в неделю на тему и только если советы включены.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.i18n import t
from app.models import HealthProfile, Receipt, ReceiptItem, SwapTipLog
from app.services.analytics import item_grams
from app.services.tz import as_utc

COOLDOWN = timedelta(days=7)


@dataclass(frozen=True)
class Rule:
    topic: str
    categories: tuple[str, ...]
    reasons: tuple[str, ...]  # хотя бы одна из причин (пусто — не важно)
    text: str


RULES = [
    Rule("soda", ("food.drinks",), ("sugar",),
         "Сладкие напитки легко заменить: вода с лимоном и мятой, айран, несладкий холодный чай или минералка. "
         "Можно начать с половины привычного объёма."),
    Rule("sweets", ("food.sweets",), (),
         "Если хочется сладкого — горсть орехов, курага, финики или яблоко с корицей дают ту же радость, "
         "но с клетчаткой и без резкого скачка сахара."),
    Rule("snacks", ("food.snacks",), (),
         "Вместо чипсов попробуйте попкорн без масла, хлебцы с сыром, запечённый нут или семечки — хрустит так же."),
    Rule("processed_meat", ("food.meat",), ("ultra_processed",),
         "Колбасу и сосиски иногда можно заменить запечённой курицей или индейкой — "
         "получается сытнее и без лишней соли."),
    Rule("fastfood", ("food.ready",), ("fried", "ultra_processed"),
         "Готовая еда выручает, но домашний вариант обычно дешевле и полезнее. "
         "Загляните в «Рецепты» — там идеи из того, что уже куплено."),
]


@dataclass
class SwapTip:
    topic: str
    items: list[str]
    kcal: int  # калорий в этих позициях чека
    sugar_g: int
    text: str


def tips_for_items(items: list[ReceiptItem]) -> list[SwapTip]:
    tips: dict[str, SwapTip] = {}
    for item in items:
        p = item.product
        cat = item.category.slug if item.category else None
        if p is None or not p.is_food or cat is None or (p.health_score or 3) > 2:
            continue
        for rule in RULES:
            if cat not in rule.categories:
                continue
            if rule.reasons and not set(rule.reasons) & set(p.unhealthy_reasons or []):
                continue
            grams = item_grams(item.quantity, item.unit, p.net_weight_g)
            tip = tips.setdefault(rule.topic, SwapTip(rule.topic, [], 0, 0, rule.text))
            tip.items.append(p.name)
            tip.kcal += round(grams * (p.kcal_100g or 0) / 100)
            tip.sugar_g += round(grams * (p.sugar_100g or 0) / 100)
            break
    return list(tips.values())


def tip_text(tip: SwapTip, lang: str | None = "ru") -> str:
    facts = []
    if tip.kcal:
        facts.append(t(lang, "~{0} ккал", tip.kcal))
    if tip.sugar_g >= 10:
        facts.append(t(lang, "~{0} г сахара", tip.sugar_g))
    head = t(lang, "В покупке «{0}»", ", ".join(tip.items[:2])) + (f" — {t(lang, ' и ').join(facts)}." if facts else ".")
    return f"🥗 {head} {t(lang, tip.text)}"


async def push_tip_for_receipt(
    session: AsyncSession, receipt: Receipt, user_id: int, lang: str | None = "ru"
) -> str | None:
    """Один совет к уведомлению о чеке — с учётом настроек и паузы между советами."""
    profile = await session.get(HealthProfile, user_id)
    if profile is not None and not profile.tips_enabled:
        return None
    now = datetime.now(UTC)
    for tip in tips_for_items(receipt.items):
        log = await session.scalar(
            select(SwapTipLog).where(SwapTipLog.user_id == user_id, SwapTipLog.topic == tip.topic)
        )
        last = as_utc(log.sent_at) if log else None
        if last and now - last < COOLDOWN:
            continue
        if log:
            log.sent_at = now
        else:
            session.add(SwapTipLog(user_id=user_id, topic=tip.topic, sent_at=now))
        await session.commit()
        return tip_text(tip, lang) + "\n" + t(lang, "(Отключить советы: /tips off)")
    return None
