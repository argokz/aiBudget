"""Короткий текст о чеке для уведомления (Telegram)."""

from collections import defaultdict
from decimal import Decimal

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
        return f"❌ Чек №{r.id} не обработан: {r.error}"
    if r.status == ReceiptStatus.processing:
        return f"⏳ Чек №{r.id} обрабатывается…"

    store = r.store.name if r.store else "магазин не определён"
    when = as_utc(r.purchased_at).astimezone(country_tz(r.country)).strftime("%d.%m.%Y %H:%M") if r.purchased_at else ""
    lines = [f"🧾 Чек №{r.id}: {money(r.total, r.currency)} — {store} {when}".rstrip()]

    by_cat: dict[str, Decimal] = defaultdict(Decimal)
    kcal = protein = fat = carbs = 0.0
    impulse = Decimal(0)
    unplanned = Decimal(0)
    for item in r.items:
        if item.planned is False:
            unplanned += item.total
        name = item.category.name_ru if item.category else "Прочее"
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

    lines.append(f"Позиций: {len(r.items)}")
    for name, amount in sorted(by_cat.items(), key=lambda x: -x[1])[:6]:
        lines.append(f"• {name}: {money(amount, r.currency)}")
    if kcal:
        lines.append(f"🍽 ~{kcal:,.0f} ккал · Б {protein:.0f} г · Ж {fat:.0f} г · У {carbs:.0f} г".replace(",", " "))
    if impulse:
        lines.append(f"⚡ Возможно спонтанные покупки: {money(impulse, r.currency)}")
    if unplanned:
        lines.append(f"🛒 Не из списка покупок: {money(unplanned, r.currency)}")
    if r.status == ReceiptStatus.needs_review and r.review_note:
        lines.append(f"⚠️ {r.review_note}")
    return "\n".join(lines)
