from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Household, Receipt, ReceiptStatus
from app.services.storage import save_image

MAX_IMAGE_BYTES = 15 * 1024 * 1024


class ReceiptInputError(ValueError):
    pass


async def create_receipt(
    session: AsyncSession,
    household_id: int,
    user_id: int,
    image: bytes | None = None,
    image_ext: str = "jpg",
    qr_text: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> Receipt:
    if not image and not qr_text:
        raise ReceiptInputError("Нужно фото чека или текст QR-кода")
    if image and len(image) > MAX_IMAGE_BYTES:
        raise ReceiptInputError("Фото слишком большое (максимум 15 МБ)")
    household = await session.get(Household, household_id)
    receipt = Receipt(
        household_id=household_id,
        user_id=user_id,
        currency=household.currency if household else get_settings().default_currency,
        status=ReceiptStatus.processing,
        qr_text=qr_text.strip() if qr_text else None,
        image_path=save_image(image, image_ext) if image else None,
        device_lat=lat,
        device_lon=lon,
    )
    session.add(receipt)
    await session.commit()
    return receipt
