"""Application configuration via Pydantic Settings.

Fails fast on invalid configuration and refuses insecure default keys in production.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration loaded from environment variables and optional .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Application
    APP_ENV: Literal["development", "test", "production"] = "development"
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8080"

    # Database
    DATABASE_URL: str = "postgresql+psycopg://voxguard:voxguard@localhost:5432/voxguard"
    MIGRATION_DATABASE_URL: str | None = None
    DB_POOL_SIZE: int = Field(default=10, ge=1, le=200)
    DB_MAX_OVERFLOW: int = Field(default=5, ge=0, le=200)

    # LLM (Groq)
    LLM_PROVIDER: Literal["groq", "disabled"] = "groq"
    LLM_FALLBACK_ENABLED: bool = True
    GROQ_API_KEY: SecretStr | None = None
    GROQ_MODEL: str = ""
    LLM_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0.0, le=300.0)
    LLM_MAX_RETRIES: int = Field(default=1, ge=0, le=5)
    LLM_MAX_CONCURRENCY: int = Field(default=8, ge=1, le=128)
    LLM_CONFIDENCE_THRESHOLD: Decimal = Field(default=Decimal("0.70"), ge=Decimal("0"), le=Decimal("1"))

    # Processing & Limits
    WORKER_CONCURRENCY: int = Field(default=8, ge=1, le=128)
    JOB_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=20)
    JOB_LEASE_SECONDS: int = Field(default=120, ge=10, le=3600)
    MAX_TRANSCRIPT_TURNS: int = Field(default=2000, ge=1, le=2000)
    MAX_TRANSCRIPT_CHARS: int = Field(default=200000, ge=100, le=2_000_000)
    MAX_REQUEST_BYTES: int = Field(default=2_000_000, ge=1024, le=50_000_000)
    POLICY_EVAL_BUDGET_MS: int = Field(default=500, ge=10, le=10_000)

    # API Auth & Hashing
    INGEST_API_KEY: SecretStr = SecretStr("change-me-ingest")
    DASHBOARD_API_KEY: SecretStr = SecretStr("change-me-dashboard")
    HMAC_SECRET: SecretStr = SecretStr("change-me-hmac-secret")

    @field_validator("GROQ_API_KEY", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped.startswith("#"):
                return None
        return value

    @field_validator("GROQ_MODEL", mode="before")
    @classmethod
    def _empty_model_comment_to_blank(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped or stripped.startswith("#"):
                return ""
            return stripped
        return value

    @field_validator("MIGRATION_DATABASE_URL", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("DATABASE_URL", "MIGRATION_DATABASE_URL")
    @classmethod
    def _validate_postgres_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        allowed_prefixes = ("postgresql+psycopg://", "postgresql://", "postgres://")
        if not value.startswith(allowed_prefixes):
            raise ValueError("Database URL must use postgresql+psycopg:// (or postgresql://) scheme")
        return value

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> Settings:
        if self.APP_ENV == "production":
            for field_name in ("INGEST_API_KEY", "DASHBOARD_API_KEY", "HMAC_SECRET"):
                secret_val = getattr(self, field_name).get_secret_value()
                if not secret_val or secret_val.startswith("change-me"):
                    raise ValueError(
                        f"{field_name} must not use a default 'change-me*' value when APP_ENV=production"
                    )
        return self

    @property
    def sqlalchemy_database_url(self) -> str:
        return self._normalize_psycopg_url(self.DATABASE_URL)

    @property
    def sqlalchemy_migration_url(self) -> str:
        raw = self.MIGRATION_DATABASE_URL or self.DATABASE_URL
        return self._normalize_psycopg_url(raw)

    @staticmethod
    def _normalize_psycopg_url(url: str) -> str:
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]

    @property
    def effective_llm_enabled(self) -> bool:
        return (
            self.LLM_PROVIDER == "groq"
            and self.GROQ_API_KEY is not None
            and bool(self.GROQ_API_KEY.get_secret_value().strip())
            and bool(self.GROQ_MODEL.strip())
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
