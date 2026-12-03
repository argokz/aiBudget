import io

import zxingcpp
from PIL import Image, ImageOps


def decode_qr(image_bytes: bytes) -> list[str]:
    """Все QR-коды на фото. Пробуем оригинал, затем ч/б и увеличенный вариант (мятые/мелкие чеки)."""
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img).convert("RGB")
    variants = [img]
    gray = ImageOps.autocontrast(img.convert("L"))
    variants.append(gray)
    if max(img.size) < 2000:
        variants.append(gray.resize((gray.width * 2, gray.height * 2)))
    for variant in variants:
        results = zxingcpp.read_barcodes(variant, formats=zxingcpp.BarcodeFormat.QRCode)
        texts = [r.text for r in results if r.text]
        if texts:
            return texts
    return []
