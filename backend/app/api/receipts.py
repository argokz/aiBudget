from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_, select

from app.api.deps import Editor, Lang, Member, SessionDep
from app.models import Category, HealthProfile, Receipt, ReceiptItem, ReceiptStatus, Role, Store
from app.schemas.receipt import ItemUpdate, ReceiptListItem, ReceiptOut, ReceiptQrIn
from app.services.nutrition.swaps import tip_text, tips_for_items
from app.services.receipts.create import ReceiptInputError, create_receipt
from app.services.receipts.pipeline import load_receipt
from app.services.receipts.queue import enqueue_receipt
from app.services.tz import as_utc

router = APIRouter(prefix="/households/{household_id}/receipts", tags=["receipts"])


async def _get_receipt(session, household_id: int, receipt_id: int) -> Receipt:
    receipt = await load_receipt(session, receipt_id)
    if receipt is None or receipt.household_id != household_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Чек не найден")
    return receipt


async def _fresh(session, receipt: Receipt) -> Receipt:
    """Перечитать чек со связями (его могла обновить фоновая обработка)."""
    return await load_receipt(session, receipt.id)


def _can_edit(member, receipt: Receipt) -> bool:
    return receipt.user_id == member.user_id or member.role in (Role.owner, Role.admin)


@router.post("", response_model=ReceiptOut, status_code=202)
async def upload_receipt(
    household_id: int,
    member: Editor,
    session: SessionDep,
    file: Annotated[UploadFile, File(description="Фото чека")],
    lat: Annotated[float | None, Form(ge=-90, le=90)] = None,
    lon: Annotated[float | None, Form(ge=-180, le=180)] = None,
):
    data = await file.read()
    ext = (file.filename or "photo.jpg").rsplit(".", 1)[-1]
    try:
        receipt = await create_receipt(session, household_id, member.user_id, image=data, image_ext=ext, lat=lat, lon=lon)
    except ReceiptInputError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    await enqueue_receipt(receipt.id)
    return await _fresh(session, receipt)


@router.post("/qr", response_model=ReceiptOut, status_code=202)
async def submit_qr(household_id: int, body: ReceiptQrIn, member: Editor, session: SessionDep):
    """QR, отсканированный в приложении (без фото)."""
    receipt = await create_receipt(
        session, household_id, member.user_id, qr_text=body.qr_text, lat=body.lat, lon=body.lon
    )
    await enqueue_receipt(receipt.id)
    return await _fresh(session, receipt)


@router.get("", response_model=list[ReceiptListItem])
async def list_receipts(
    household_id: int,
    member: Member,
    session: SessionDep,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    receipt_status: Annotated[ReceiptStatus | None, Query(alias="status")] = None,
    user_id: int | None = None,
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    q = select(Receipt).where(Receipt.household_id == household_id)
    if date_from:
        q = q.where(Receipt.purchased_at >= as_utc(date_from))
    if date_to:
        q = q.where(Receipt.purchased_at < as_utc(date_to))
    if receipt_status:
        q = q.where(Receipt.status == receipt_status)
    if user_id:
        q = q.where(Receipt.user_id == user_id)
    term = (search or "").strip().removeprefix("№").removeprefix("#").strip().lower()
    if term:
        fold = func.receipt_search_fold if session.get_bind().dialect.name == "sqlite" else func.lower
        conditions = [fold(column).contains(term, autoescape=True) for column in (Store.name, Store.chain, Store.address)]
        if term.isascii() and term.isdigit() and len(term) <= 10:
            number = int(term)
            if number <= 2_147_483_647:
                conditions.append(Receipt.id == number)
        q = q.outerjoin(Store, Receipt.store_id == Store.id).where(or_(*conditions))
    q = q.order_by(Receipt.purchased_at.desc().nulls_first(), Receipt.id.desc()).limit(limit).offset(offset)
    return (await session.scalars(q)).all()


@router.get("/{receipt_id}", response_model=ReceiptOut)
async def get_receipt(household_id: int, receipt_id: int, member: Member, session: SessionDep, lang: Lang):
    receipt = await _get_receipt(session, household_id, receipt_id)
    out = ReceiptOut.model_validate(receipt)
    profile = await session.get(HealthProfile, member.user_id)
    if profile is None or profile.tips_enabled:
        out.tips = [tip_text(tip, lang) for tip in tips_for_items(receipt.items)]
    return out


@router.delete("/{receipt_id}", status_code=204)
async def delete_receipt(household_id: int, receipt_id: int, member: Editor, session: SessionDep):
    receipt = await _get_receipt(session, household_id, receipt_id)
    if not _can_edit(member, receipt):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Удалять можно только свои чеки")
    await session.delete(receipt)
    await session.commit()


@router.post("/{receipt_id}/reprocess", response_model=ReceiptOut, status_code=202)
async def reprocess(household_id: int, receipt_id: int, member: Editor, session: SessionDep):
    receipt = await _get_receipt(session, household_id, receipt_id)
    if not _can_edit(member, receipt):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
    receipt.status = ReceiptStatus.processing
    receipt.error = None
    await session.commit()
    await enqueue_receipt(receipt.id)
    return await _fresh(session, receipt)


@router.patch("/{receipt_id}/items/{item_id}", response_model=ReceiptOut)
async def update_item(
    household_id: int, receipt_id: int, item_id: int, body: ItemUpdate, member: Editor, session: SessionDep
):
    receipt = await _get_receipt(session, household_id, receipt_id)
    if not _can_edit(member, receipt):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
    item = next((i for i in receipt.items if i.id == item_id), None)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Позиция не найдена")
    if body.category_id is not None:
        if await session.get(Category, body.category_id) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нет такой категории")
        item.category_id = body.category_id
        item.category_overridden = True
    for field in ("raw_name", "quantity", "total", "is_impulse"):
        value = getattr(body, field)
        if value is not None:
            setattr(item, field, value)
    if body.quantity is not None or body.total is not None:
        item.unit_price = (item.total / item.quantity).quantize(Decimal("0.01"))
    if receipt.status == ReceiptStatus.needs_review:
        items_sum = sum((i.total for i in receipt.items), Decimal(0))
        if receipt.total is not None and abs(items_sum - receipt.total) <= max(Decimal(1), receipt.total / 100):
            receipt.status = ReceiptStatus.done
            receipt.review_note = None
    await session.commit()
    return await _fresh(session, receipt)


@router.delete("/{receipt_id}/items/{item_id}", response_model=ReceiptOut)
async def delete_item(household_id: int, receipt_id: int, item_id: int, member: Editor, session: SessionDep):
    receipt = await _get_receipt(session, household_id, receipt_id)
    if not _can_edit(member, receipt):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
    item = await session.get(ReceiptItem, item_id)
    if item is None or item.receipt_id != receipt.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Позиция не найдена")
    await session.delete(item)
    await session.commit()
    return await _fresh(session, receipt)
