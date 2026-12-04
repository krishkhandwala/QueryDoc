from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "QueryDoctor"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False

    # Internal metadata database (isolated from monitored customer databases)
    DATABASE_URL: str = "sqlite:///./querydoctor_internal.db"

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"

    # Symmetric encryption key for stored database credentials (Fernet base64 key)
    ENCRYPTION_KEY: str = ""

    # Safety defaults for monitored target databases
    DEFAULT_CONNECT_TIMEOUT_SEC: int = 5
    DEFAULT_STATEMENT_TIMEOUT_MS: int = 5000
    MAX_STATEMENT_TIMEOUT_MS: int = 30000

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
