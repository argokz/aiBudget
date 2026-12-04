"""Показать структуру QR на фото для диагностики интеграций ОФД."""

import argparse
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from app.services.receipts.qr.decode import decode_qr
from app.services.receipts.qr.registry import HANDLERS


def describe(code: str) -> str:
    handler = next((h.name for h in HANDLERS if h.match(code)), None)
    try:
        url = urlsplit(code)
    except ValueError:
        return "некорректный QR"
    if handler is None:
        return f"неизвестный формат, домен {url.hostname}" if url.hostname else "неизвестный формат"
    fields = parse_qsl(url.query if url.hostname else code, keep_blank_values=True)
    keys = ", ".join(sorted({name for name, _ in fields}))
    return f"{handler}, домен {url.hostname or '—'}, параметры {keys or '—'}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photos", nargs="+", type=Path)
    for index, photo in enumerate(parser.parse_args().photos, 1):
        try:
            descriptions = [describe(code) for code in decode_qr(photo.read_bytes())]
        except OSError:
            descriptions = ["файл недоступен"]
        print(f"Фото {index}: {' | '.join(descriptions) or 'QR не найден'}")


if __name__ == "__main__":
    main()
