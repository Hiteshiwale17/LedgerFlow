"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Convert postgres:// or postgresql:// URLs to postgresql+asyncpg://."""
    stripped = url.strip()
    if stripped.startswith("postgres://"):
        return "postgresql+asyncpg://" + stripped[len("postgres://") :]
    if stripped.startswith("postgresql://") and "+asyncpg" not in stripped:
        return "postgresql+asyncpg://" + stripped[len("postgresql://") :]
    return stripped


class Settings(BaseSettings):
    """Typed, environment-driven settings for LedgerFlow."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/ledgerflow",
    )
    test_database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/ledgerflow_test",
    )
    db_pool_size: int = Field(default=10, ge=1, le=100)

    # Worker pool
    worker_concurrency: int = Field(default=8, ge=1, le=128)
    queue_maxsize: int = Field(default=100, ge=1, le=10000)
    claim_batch_size: int = Field(default=20, ge=1, le=500)
    lease_seconds: int = Field(default=30, ge=1, le=600)
    reaper_interval_seconds: float = Field(default=10.0, gt=0.0, le=300.0)
    max_attempts: int = Field(default=5, ge=1, le=20)
    backoff_base_seconds: float = Field(default=1.0, gt=0.0, le=60.0)
    backoff_cap_seconds: float = Field(default=60.0, gt=0.0, le=3600.0)
    worker_embedded: bool = False

    # Ingestion & reconciliation
    ingest_high_watermark: int = Field(default=10000, ge=1)
    idempotency_ttl_hours: int = Field(default=24, ge=1)
    recon_tolerance_hours: int = Field(default=24, ge=0)
    rate_limit_per_second: float = Field(default=0.0, ge=0.0)
    max_csv_upload_bytes: int = Field(default=25 * 1024 * 1024, ge=1024)

    # Security & simulator
    admin_key: str = Field(default="")
    simulator_max_rate: int = Field(default=200, ge=1, le=500)
    simulator_max_seconds: int = Field(default=300, ge=1, le=3600)
    cors_origins: str = Field(default="http://localhost:5173,http://localhost:8000")
    enable_docs: bool = True

    # ML
    anomaly_contamination: str = Field(default="auto")
    models_dir: str = Field(default="data/models")

    # Observability
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    environment: str = "development"

    @field_validator("database_url", "test_database_url", mode="before")
    @classmethod
    def _normalize_db_urls(cls, value: str) -> str:
        return normalize_database_url(value)

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
