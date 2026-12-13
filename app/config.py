from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./neurosurgery_hub.db"
    app_timezone: str = "Europe/Rome"
    daily_sync_hour: int = 7
    daily_sync_minute: int = 0
    cron_secret: str = "change-me-in-production"

    ncbi_api_key: str = ""
    ncbi_email: str = "neurosurgery-hub@example.org"

    gemini_api_key: str = ""

    resend_api_key: str = ""
    resend_from_email: str = "briefing@neurosurgeryhub.org"
    app_base_url: str = "http://127.0.0.1:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
