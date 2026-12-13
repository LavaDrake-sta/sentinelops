"""Typed application configuration.

All configuration comes from environment variables (optionally a local `.env` file).
Nothing secret has a default value: the app refuses to start without DATABASE_URL.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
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

    # Public URL agents use to reach this API (put into install commands).
    # Defaults to the URL of the incoming request when unset.
    public_api_url: str | None = None

    @field_validator("public_api_url", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return value or None  # PUBLIC_API_URL="" from Compose means "not set"

    # pip-installable source of the agent, used by install.sh.
    agent_install_source: str = (
        "git+https://github.com/LavaDrake-sta/sentinelops.git#subdirectory=agent"
    )

    # Background jobs (heartbeat check, retention). Disabled in tests.
    background_jobs_enabled: bool = True
    heartbeat_check_interval_seconds: float = Field(default=30, gt=0)
    # A server is offline when its agent has been silent this long (3 missed 15 s cycles
    # plus margin).
    heartbeat_timeout_seconds: int = Field(default=60, ge=15)
    retention_interval_seconds: float = Field(default=3600, gt=0)
    metrics_retention_days: int = Field(default=7, ge=1)
    logs_retention_days: int = Field(default=14, ge=1)

    # Sign-in. The cookie is HTTPS-only unless this is turned off (local http only).
    session_cookie_secure: bool = True
    # First start: create this admin if there are no users (password >= 12 characters).
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    # Alert engine
    alert_evaluation_interval_seconds: float = Field(default=30, gt=0)
    # Optional: POST opened/resolved alerts here (Slack/Discord-compatible JSON "text").
    alert_webhook_url: str | None = None

    # Controlled recovery (see docs/adr/0008): how long a queued action waits for the agent,
    # and how long a taken action may run before it is reported as "no result".
    recovery_queue_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    recovery_result_deadline_seconds: int = Field(default=180, ge=30, le=3600)
    recovery_expiry_interval_seconds: float = Field(default=15, gt=0)

    # Abuse limits for the public agent endpoints (see app/core/ratelimit.py).
    max_request_body_bytes: int = Field(default=5 * 1024 * 1024, ge=64 * 1024)
    agent_requests_per_minute: int = Field(default=120, ge=1)
    auth_failures_per_ip: int = Field(default=10, ge=1)
    auth_failure_window_seconds: float = Field(default=300, gt=0)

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
