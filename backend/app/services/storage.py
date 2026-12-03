"""Хранилище фото чеков. Сейчас — локальный диск (том docker); интерфейс позволяет заменить на S3."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings


def _root() -> Path:
    return get_settings().storage_dir.resolve()


def save_image(data: bytes, ext: str = "jpg") -> str:
    ext = ext.lower().lstrip(".") if ext.lower().lstrip(".") in {"jpg", "jpeg", "png", "webp", "heic"} else "jpg"
    rel = Path(datetime.now(UTC).strftime("%Y/%m")) / f"{uuid.uuid4().hex}.{ext}"
    path = _root() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(rel)


def load_image(rel: str) -> bytes:
    path = (_root() / rel).resolve()
    if _root() not in path.parents:
        raise ValueError("invalid storage path")
    return path.read_bytes()
