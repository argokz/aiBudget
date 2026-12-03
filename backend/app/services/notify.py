"""Уведомления пользователю в Telegram через Bot API (работает из API, воркера и бота)."""

import logging

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


async def send_telegram(chat_id: int, text: str, reply_markup: dict | None = None) -> bool:
    token = get_settings().telegram_bot_token
    if not token:
        return False
    payload: dict = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            resp = await http.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload)
        return resp.status_code == 200
    except httpx.HTTPError as e:
        log.warning("telegram notify failed: %s", e)
        return False
