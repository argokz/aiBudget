"""Часовые пояса стран: время на чеке — местное, храним в UTC, группируем по дням в поясе семьи."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

COUNTRY_TZ = {
    "KZ": "Asia/Almaty",
    "UZ": "Asia/Tashkent",
    "KG": "Asia/Bishkek",
    "RU": "Europe/Moscow",
    "BY": "Europe/Minsk",
    "AM": "Asia/Yerevan",
    "GE": "Asia/Tbilisi",
    "AZ": "Asia/Baku",
    "UA": "Europe/Kyiv",
}


def country_tz(country: str | None) -> ZoneInfo:
    return ZoneInfo(COUNTRY_TZ.get(country or "", "UTC"))


def as_utc(dt: datetime | None) -> datetime | None:
    """Наивное время из БД (SQLite теряет пояс) считаем UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def local_receipt_time_to_utc(dt: datetime | None, country: str | None) -> datetime | None:
    """Время с чека (местное, без пояса) → UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=country_tz(country))
    return dt.astimezone(UTC)
