"""Тонкая обёртка над Anthropic SDK: structured output, фоллбэк при отказе, ретраи."""

import logging
from functools import lru_cache
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel

from app.config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AIError(Exception):
    pass


class AINotConfigured(AIError):
    pass


@lru_cache
def get_client() -> anthropic.AsyncAnthropic:
    s = get_settings()
    # Без ключа SDK возьмёт учётные данные из `ant auth login` / окружения.
    return anthropic.AsyncAnthropic(api_key=s.anthropic_api_key, max_retries=3) if s.anthropic_api_key \
        else anthropic.AsyncAnthropic(max_retries=3)


async def parse(
    output: type[T],
    content: list[dict[str, Any]] | str,
    *,
    system: str,
    model: str | None = None,
    max_tokens: int = 16000,
    effort: str | None = None,
) -> T:
    """Один запрос с валидированным structured output. Бросает AIError при неудаче."""
    s = get_settings()
    model = model or s.claude_model
    kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        # Системный промпт стабилен → кэшируется между запросами.
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": content}],
        "output_format": output,
        "output_config": {"effort": effort or s.claude_effort},
    }
    if s.claude_fallbacks:
        kwargs["betas"] = [FALLBACK_BETA]
        kwargs["fallbacks"] = "default"

    # 429/5xx/сетевые ошибки SDK ретраит сам (max_retries).
    try:
        response = await get_client().beta.messages.parse(**kwargs)
    except anthropic.AuthenticationError as e:
        raise AINotConfigured("Claude API: нет или неверный ключ (ANTHROPIC_API_KEY)") from e
    except anthropic.RateLimitError as e:
        raise AIError("Claude API: превышен лимит запросов, попробуйте позже") from e
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API ошибка {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise AIError("Claude API недоступен (сеть)") from e
    except TypeError as e:  # нет учётных данных вообще
        raise AINotConfigured(f"Claude API не настроен: {e}") from e

    if response.stop_reason == "refusal":
        raise AIError("Claude отказался обрабатывать запрос")
    if response.stop_reason == "max_tokens":
        raise AIError("Ответ Claude обрезан (max_tokens)")
    if response.parsed_output is None:
        raise AIError("Claude вернул ответ не по схеме")
    log.debug("claude %s usage=%s request_id=%s", model, response.usage, response._request_id)
    return response.parsed_output
