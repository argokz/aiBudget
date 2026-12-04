from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "aiBudget"
    database_url: str = "sqlite+aiosqlite:///./aibudget.db"
    # Если не задан — чеки обрабатываются в фоне внутри API-процесса (удобно для разработки).
    redis_url: str | None = None

    jwt_secret: str = ""
    jwt_ttl_minutes: int = 60 * 24 * 30

    storage_dir: Path = Path("./data/receipts")

    # Claude
    anthropic_api_key: str | None = None
    claude_model: str = "claude-opus-5-5"
    # Модель для массовой категоризации товаров; по умолчанию та же, можно задать claude-haiku-5-5.
    claude_model_fast: str | None = None
    claude_effort: str = "medium"
    claude_fallbacks: bool = True

    # Telegram
    telegram_bot_token: str | None = None
    telegram_bot_username: str | None = None
    api_base_url: str = "http://localhost:8000"

    # Проверка чеков РФ через proverkacheka.com (опционально)
    proverkacheka_token: str | None = None

    # Геокодирование: nominatim | 2gis | none
    geocoder: str = "nominatim"
    twogis_api_key: str | None = None
    geocoder_user_agent: str = "aiBudget/0.1"

    # КБЖУ и вес по штрихкоду из открытой базы Open Food Facts
    openfoodfacts_enabled: bool = True

    default_currency: str = "KZT"
    default_country: str = "KZ"

    # Сравнение цен показываем только при достаточном объёме анонимных данных
    price_compare_min_households: int = 3
    price_compare_max_age_days: int = 30

    @property
    def claude_categorize_model(self) -> str:
        return self.claude_model_fast or self.claude_model


@lru_cache
def get_settings() -> Settings:
    return Settings()
