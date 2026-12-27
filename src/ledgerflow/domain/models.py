"""Pure Python domain models (no ORM or framework dependencies)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from ledgerflow.domain.enums import (
    Direction,
    DriftStatus,
    EventStatus,
    EventType,
    MismatchType,
    ReconStatus,
    ReplayResult,
)

UPI_ACCOUNT_PATTERN = re.compile(r"^[a-z0-9._-]+@[a-z]+$")


def validate_upi_account(account: str) -> bool:
    """Return True if account matches UPI-style handle format."""
    return bool(UPI_ACCOUNT_PATTERN.match(account))


@dataclass(frozen=True, slots=True)
class NewEvent:
    """Validated input required to ingest a new payment event."""

    id: UUID
    idempotency_key: str
    event_type: EventType
    payer_account: str
    payee_account: str
    amount_minor: int
    currency: str
    payload: dict[str, Any]
    request_hash: str
    received_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Event:
    """Persisted payment event."""

    id: UUID
    idempotency_key: str
    event_type: EventType
    payer_account: str
    payee_account: str
    amount_minor: int
    currency: str
    payload: dict[str, Any]
    status: EventStatus
    attempts: int
    next_attempt_at: datetime
    last_error: str | None
    locked_by: str | None
    locked_until: datetime | None
    version: int
    received_at: datetime
    processed_at: datetime | None


@dataclass(frozen=True, slots=True)
class EventTransition:
    """Single immutable state transition recorded for event timeline."""

    id: int
    event_id: UUID
    from_status: EventStatus | None
    to_status: EventStatus
    reason: str | None
    worker_id: str | None
    at: datetime


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """Immutable double-entry ledger line item."""

    id: int
    event_id: UUID
    account: str
    direction: Direction
    amount_minor: int
    currency: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DLQRecord:
    """Dead-letter queue entry for a failed event."""

    id: int
    event_id: UUID
    error: str
    attempts: int
    failed_at: datetime
    replayed_at: datetime | None
    replay_result: ReplayResult | None
    replay_count: int = 0


@dataclass(frozen=True, slots=True)
class InsertResult:
    """Outcome of idempotent event insertion."""

    outcome: Literal["created", "duplicate_same", "duplicate_conflict"]
    event_id: UUID
    stored_response: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SettlementRow:
    """Single validated row streamed from a settlement CSV."""

    external_ref: str
    amount_minor: int
    settled_at: datetime


@dataclass(frozen=True, slots=True)
class ReconciliationRun:
    """Summary of one reconciliation execution."""

    id: UUID
    source_name: str
    file_sha256: str
    as_of: datetime
    started_at: datetime
    finished_at: datetime | None
    status: ReconStatus
    total_matched: int
    total_mismatch: int


@dataclass(frozen=True, slots=True)
class Mismatch:
    """Single mismatch discovered during reconciliation."""

    id: int
    run_id: UUID
    event_id: UUID | None
    external_ref: str | None
    mismatch_type: MismatchType
    ledger_amount: int | None
    settled_amount: int | None
    detected_at: datetime
    anomaly_score: float | None = None
    is_anomaly: bool | None = None


@dataclass(frozen=True, slots=True)
class AnomalyScoreRecord:
    """Stored IsolationForest anomaly score for a mismatch."""

    id: int
    mismatch_id: int
    model_version: str
    score: float
    is_anomaly: bool
    scored_at: datetime


@dataclass(frozen=True, slots=True)
class DriftReportRecord:
    """Stored PSI drift evaluation for one feature and window."""

    id: int
    feature: str
    psi: float | None
    status: DriftStatus
    window_start: datetime
    window_end: datetime
    created_at: datetime
    baseline_hist: list[float] = field(default_factory=list)
    current_hist: list[float] = field(default_factory=list)
    bin_edges: list[float] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class WorkerHeartbeat:
    """Live heartbeat record for a worker process."""

    worker_id: str
    started_at: datetime
    last_seen: datetime
    processed_count: int
    pid: int


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    """Periodic metrics snapshot stored in PostgreSQL for UI charts."""

    ts: datetime
    ingested: int
    posted: int
    retried: int
    dlq: int
    queue_depth: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    duplicates_served: int
