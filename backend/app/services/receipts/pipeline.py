"""Обработка чека: QR (фискальный портал) → иначе фото через Claude → товары, категории,
магазин и геолокация, наблюдения цен."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Household, Receipt, ReceiptItem, ReceiptSource, ReceiptStatus
from app.schemas.extraction import ReceiptData
from app.services.ai.categorize import classify_items
from app.services.ai.client import AIError
from app.services.categories import categories_by_slug
from app.services.geo.stores import has_city, household_city, resolve_store
from app.services.prices.observations import record_observations
from app.services.receipts.extract import extract_from_image, extraction_to_data
from app.services.receipts.qr.decode import decode_qr
from app.services.receipts.qr.http import fiscal_http_client
from app.services.receipts.qr import kz_wofd
from app.services.receipts.qr.kz_oofd import fetch_by_requisites, looks_like_kazakhtelecom
from app.services.receipts.qr.registry import fetch_from_qr
from app.services.shopping import match_receipt
from app.services.storage import load_image
from app.services.tz import local_receipt_time_to_utc

log = logging.getLogger(__name__)

class ReceiptRejected(Exception):
    pass


def _merge_header(main: ReceiptData, qr: ReceiptData | None) -> ReceiptData:
    """Шапка из QR точнее распознанной по фото: сумма, дата, фискальный признак."""
    if qr is None:
        return main
    for field in ("total", "purchased_at", "fiscal_id", "country", "currency", "tax_id"):
        value = getattr(qr, field)
        if value is not None:
            setattr(main, field, value)
    main.raw = {**main.raw, "qr": qr.raw}
    return main


async def _acquire_data(
    receipt: Receipt, image: bytes | None, country_hint: str, http: httpx.AsyncClient
) -> ReceiptData:
    qr_texts = [receipt.qr_text] if receipt.qr_text else (decode_qr(image) if image else [])
    qr_data, qr_used = await fetch_from_qr(qr_texts, http)
    if qr_used:
        receipt.qr_text = qr_used
    if qr_data and qr_data.items:
        return qr_data

    if image is None:
        if qr_used:
            raise ReceiptRejected("По QR-коду не удалось получить состав чека — пришлите фото чека")
        raise ReceiptRejected("QR-код не распознан как фискальный — пришлите фото чека")

    extraction = await extract_from_image(image, country_hint=(qr_data.country if qr_data else None) or country_hint)
    if not extraction.is_receipt:
        raise ReceiptRejected("На фото не найден кассовый чек")
    data = _merge_header(extraction_to_data(extraction, source="vision"), qr_data)

    # Казахстан: QR смят/не прочитался, но реквизиты напечатаны — берём точный чек из ОФД.
    if (data.country or country_hint) == "KZ":
        try:
            if kz_wofd.looks_like_wofd(extraction.ofd_operator):
                exact = await kz_wofd.fetch_by_requisites(
                    extraction.fiscal_id, extraction.kkm_code, data.purchased_at, http
                )
            elif looks_like_kazakhtelecom(extraction.ofd_operator):
                exact = await fetch_by_requisites(
                    extraction.fiscal_id, extraction.kkm_code, data.total, data.purchased_at, http
                )
            else:
                exact = None
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.info("ofd by requisites failed (%s)", type(e).__name__)
            exact = None
        if exact is not None and exact.items:
            return exact
    if not extraction.items:
        raise ReceiptRejected("Не удалось прочитать позиции чека — сфотографируйте ровнее и при хорошем свете")
    return data


async def _find_duplicate(
    session: AsyncSession, receipt: Receipt, data: ReceiptData, country: str | None = None
) -> Receipt | None:
    conds = []
    if data.fiscal_id:
        conds.append(Receipt.fiscal_id == data.fiscal_id)
    if receipt.qr_text:
        conds.append(Receipt.qr_text == receipt.qr_text)
    # Нефискальный чек (кафе, «копия клиента»): ни ФП, ни QR — тот же итог в ту же минуту = тот же чек
    # (например, один чек сфотографировали и в боте, и в приложении).
    if not data.fiscal_id and data.total and data.purchased_at:
        at = local_receipt_time_to_utc(data.purchased_at, data.country or country)
        conds.append(and_(
            Receipt.total == data.total,
            Receipt.purchased_at >= at - timedelta(minutes=1),
            Receipt.purchased_at <= at + timedelta(minutes=1),
        ))
    if not conds:
        return None
    return await session.scalar(
        select(Receipt).where(
            Receipt.household_id == receipt.household_id,
            Receipt.id != receipt.id,
            Receipt.status != ReceiptStatus.failed,
            or_(*conds),
        ).limit(1)
    )


def _check_total(receipt: Receipt) -> str | None:
    items_sum = sum((i.total for i in receipt.items), Decimal(0))
    if receipt.total is None:
        receipt.total = items_sum
        return None
    diff = abs(items_sum - receipt.total)
    if diff > max(Decimal(1), receipt.total * Decimal("0.01")):
        return f"Сумма позиций {items_sum} не совпадает с итогом {receipt.total} — проверьте позиции"
    return None


async def load_receipt(session: AsyncSession, receipt_id: int) -> Receipt | None:
    """Чек со всеми связями, свежий из БД (даже если объект уже есть в сессии)."""
    return await session.get(
        Receipt,
        receipt_id,
        options=[
            selectinload(Receipt.store),
            selectinload(Receipt.items).selectinload(ReceiptItem.product),
            selectinload(Receipt.items).selectinload(ReceiptItem.category),
        ],
        populate_existing=True,
    )


async def process_receipt(session: AsyncSession, receipt_id: int, http: httpx.AsyncClient | None = None) -> Receipt:
    receipt = await load_receipt(session, receipt_id)
    if receipt is None:
        raise ValueError(f"receipt {receipt_id} not found")
    household = await session.get(Household, receipt.household_id)
    own_http = http is None
    http = http or fiscal_http_client()
    try:
        image = load_image(receipt.image_path) if receipt.image_path else None
        data = await _acquire_data(receipt, image, household.country, http)

        dup = await _find_duplicate(session, receipt, data, household.country)
        if dup:
            raise ReceiptRejected(f"Этот чек уже добавлен (№{dup.id})")

        device = (receipt.device_lat, receipt.device_lon) if receipt.device_lat is not None else None
        city = None if has_city(data.address) else await household_city(session, receipt.household_id)
        store = await resolve_store(session, data, http, device, city_hint=city)

        receipt.source = ReceiptSource(data.source)
        receipt.store_id = store.id if store else None
        receipt.country = data.country or household.country
        receipt.currency = data.currency or household.currency
        receipt.purchased_at = local_receipt_time_to_utc(data.purchased_at, receipt.country)
        receipt.total = data.total
        receipt.fiscal_id = data.fiscal_id
        receipt.raw = data.model_dump(mode="json", include={"raw", "store_name", "address", "items"})

        notes = []
        try:
            products = await classify_items(
                session,
                [i.name for i in data.items],
                data.store_chain or data.store_name,
                receipt.country,
                barcodes=[i.barcode for i in data.items],
            )
        except AIError as e:
            log.warning("classification failed for receipt %s: %s", receipt.id, e)
            products = [None] * len(data.items)
            notes.append("Не удалось определить категории — уточните вручную")

        cats = await categories_by_slug(session)
        cats_by_id = {c.id: c for c in cats.values()}
        other = cats.get("other")
        receipt.items.clear()
        for pos, (item, product) in enumerate(zip(data.items, products, strict=True)):
            category = cats_by_id.get(product.category_id) if product and product.category_id else other
            receipt.items.append(
                ReceiptItem(
                    position=pos,
                    raw_name=item.name[:500],
                    quantity=Decimal(str(item.quantity or 1)),
                    unit=item.unit,
                    unit_price=Decimal(str(item.unit_price)) if item.unit_price is not None else None,
                    total=Decimal(str(item.total)),
                    product_id=product.id if product else None,
                    category_id=category.id if category else None,
                    is_impulse=bool(category and category.impulse_prone),
                )
            )
        await session.flush()
        await match_receipt(session, receipt, products)

        if note := _check_total(receipt):
            notes.append(note)
        receipt.review_note = "\n".join(notes) or None
        receipt.status = ReceiptStatus.needs_review if notes else ReceiptStatus.done
        receipt.error = None
        await record_observations(session, receipt)
        await session.commit()
    except (ReceiptRejected, AIError) as e:
        await session.rollback()
        receipt = await load_receipt(session, receipt_id)
        receipt.status = ReceiptStatus.failed
        receipt.error = str(e)
        await session.commit()
    except Exception:
        log.exception("receipt %s processing crashed", receipt_id)
        await session.rollback()
        receipt = await load_receipt(session, receipt_id)
        receipt.status = ReceiptStatus.failed
        receipt.error = "Внутренняя ошибка обработки чека"
        await session.commit()
    finally:
        if own_http:
            await http.aclose()
    return await load_receipt(session, receipt_id)
