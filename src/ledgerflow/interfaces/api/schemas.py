"""Pydantic v2 request and response schemas for the LedgerFlow API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ledgerflow.domain.enums import EventType
from ledgerflow.domain.models import validate_upi_account


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class EventCreateRequest(BaseModel):
    """Strict UPI-style payment event ingestion payload. Money is strictly integer paise."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "event_type": "PAYMENT",
                    "payer_account": "aarav.12@okaxis",
                    "payee_account": "swiggy@okhdfcbank",
                    "amount_minor": 49900,
                    "currency": "INR",
                    "payload": {"channel": "UPI", "merchant_cat": "food"},
                }
            ]
        }
    )

    event_type: EventType = EventType.PAYMENT
    payer_account: str = Field(..., min_length=3, max_length=120)
    payee_account: str = Field(..., min_length=3, max_length=120)
    amount_minor: int = Field(
        ..., gt=0, strict=True, description="Integer paise (>0). Never float."
    )
    currency: str = Field(default="INR", pattern="^INR$")
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("payer_account", "payee_account")
    @classmethod
    def _validate_upi(cls, value: str) -> str:
        if not validate_upi_account(value):
            raise ValueError("Account must match UPI handle format: name@bank (lowercase)")
        return value


class EventIngestResponse(BaseModel):
    event_id: str
    status: str


class DLQReplayRequest(BaseModel):
    event_ids: list[str] | None = None
    replay_all: bool = False
    limit: int = Field(default=200, ge=1, le=500)


class SimulatorStartRequest(BaseModel):
    rate: int = Field(default=25, ge=1, le=500)
    duration_seconds: int = Field(default=60, ge=1, le=3600)
    duplicate_rate: float = Field(default=0.05, ge=0.0, le=0.9)
    bad_data_rate: float = Field(default=0.01, ge=0.0, le=0.5)
    retryable_failure_rate: float = Field(default=0.03, ge=0.0, le=0.9)
    permanent_failure_rate: float = Field(default=0.01, ge=0.0, le=0.5)
    burst_mode: bool = False
    anomaly_rate: float = Field(default=0.03, ge=0.0, le=0.8)
    drift_shift: bool = False
    seed: int = 42
    scenario: str | None = None


class SettlementGenerateRequest(BaseModel):
    seed: int = 42
    missing_in_settlement_rate: float = Field(default=0.04, ge=0.0, le=0.5)
    amount_diff_rate: float = Field(default=0.05, ge=0.0, le=0.5)
    missing_in_ledger_count: int = Field(default=10, ge=0, le=500)
    anomaly_amount_tamper_rate: float = Field(default=0.03, ge=0.0, le=0.5)
    run_reconciliation: bool = False
    source_name: str | None = None


class AnomalyScoreRequest(BaseModel):
    retrain: bool = False


class DriftCheckRequest(BaseModel):
    window_minutes: int = Field(default=720, ge=1, le=1440)
