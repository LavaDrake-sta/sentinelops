"""Typed application configuration.

All configuration comes from environment variables (optionally a local `.env` file).
Nothing secret has a default value: the app refuses to start without DATABASE_URL.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ASYNC_DRIVERS = ("postgresql+asyncpg://", "postgresql+psycopg://")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "SentinelOps"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    database_url: str = Field(description="SQLAlchemy async URL (postgresql+asyncpg://...)")
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    cors_origins: list[str] = Field(default_factory=list)

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        # asyncpg in production; psycopg (v3, async mode) is also accepted.
        if not value.startswith(ASYNC_DRIVERS):
            raise ValueError("DATABASE_URL must use an async driver: postgresql+asyncpg://")
        return value


@lru_cache
def get_settings() -> Settings:
    """Process-wide settings, read once. Tests build their own `Settings` instead."""
    return Settings()  # values come from the environment
