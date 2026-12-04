"""Короткий текст о чеке для уведомления (Telegram)."""

from collections import defaultdict
from decimal import Decimal

from app.i18n import category_name, localize_text, t
from app.models import Receipt, ReceiptStatus
from app.services.tz import as_utc, country_tz

CURRENCY_SIGN = {"KZT": "₸", "RUB": "₽", "UZS": "сум", "KGS": "сом", "USD": "$", "EUR": "€"}


def money(amount: Decimal | float | None, currency: str) -> str:
    if amount is None:
        return "—"
    value = Decimal(str(amount)).quantize(Decimal("0.01"))
    text = f"{value:,.2f}".replace(",", " ").removesuffix(".00")
    return f"{text} {CURRENCY_SIGN.get(currency, currency)}"


def receipt_summary(r: Receipt, lang: str = "ru") -> str:
    if r.status == ReceiptStatus.failed:
        return t(lang, "❌ Чек №{0} не обработан: {1}", r.id, localize_text(lang, r.error))
    if r.status == ReceiptStatus.processing:
        return t(lang, "⏳ Чек №{0} обрабатывается…", r.id)

    store = r.store.name if r.store else t(lang, "магазин не определён")
    when = as_utc(r.purchased_at).astimezone(country_tz(r.country)).strftime("%d.%m.%Y %H:%M") if r.purchased_at else ""
    lines = [t(lang, "🧾 Чек №{0}: {1} — {2} {3}", r.id, money(r.total, r.currency), store, when).rstrip()]

    by_cat: dict[str, Decimal] = defaultdict(Decimal)
    kcal = protein = fat = carbs = 0.0
    impulse = Decimal(0)
    unplanned = Decimal(0)
    for item in r.items:
        if item.planned is False:
            unplanned += item.total
        name = category_name(item.category.slug, lang) if item.category else t(lang, "Прочее")
        by_cat[name] += item.total
        if item.is_impulse:
            impulse += item.total
        p = item.product
        if p and p.is_food and p.kcal_100g is not None:
            grams = float(item.quantity) * 1000 if item.unit in ("kg", "l") else float(item.quantity) * (p.net_weight_g or 0)
            kcal += grams * p.kcal_100g / 100
            protein += grams * (p.protein_100g or 0) / 100
            fat += grams * (p.fat_100g or 0) / 100
            carbs += grams * (p.carbs_100g or 0) / 100

    lines.append(t(lang, "Позиций: {0}", len(r.items)))
    for name, amount in sorted(by_cat.items(), key=lambda x: -x[1])[:6]:
        lines.append(f"• {name}: {money(amount, r.currency)}")
    if kcal:
        lines.append(t(lang, "🍽 ~{0} ккал · Б {1} г · Ж {2} г · У {3} г", f"{kcal:,.0f}".replace(",", " "),
                       f"{protein:.0f}", f"{fat:.0f}", f"{carbs:.0f}"))
    if impulse:
        lines.append(t(lang, "⚡ Возможно спонтанные покупки: {0}", money(impulse, r.currency)))
    if unplanned:
        lines.append(t(lang, "🛒 Не из списка покупок: {0}", money(unplanned, r.currency)))
    if r.status == ReceiptStatus.needs_review and r.review_note:
        lines.append(f"⚠️ {localize_text(lang, r.review_note)}")
    return "\n".join(lines)
