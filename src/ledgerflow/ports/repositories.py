"""Repository protocols defining contracts implemented by database adapters."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from ledgerflow.domain.enums import (
    Direction,
    EventStatus,
    EventType,
    MismatchType,
    ReconStatus,
    ReplayResult,
)
from ledgerflow.domain.models import (
    AnomalyScoreRecord,
    DLQRecord,
    DriftReportRecord,
    Event,
    EventTransition,
    InsertResult,
    LedgerEntry,
    MetricsSnapshot,
    Mismatch,
    NewEvent,
    ReconciliationRun,
    SettlementRow,
    WorkerHeartbeat,
)


class EventRepo(Protocol):
    """Persistence contract for payment events, idempotency keys, and transitions."""

    async def insert_if_absent(self, new_event: NewEvent) -> InsertResult:
        """Atomically insert event and idempotency record via ON CONFLICT DO NOTHING."""
        ...

    async def claim_batch(
        self,
        *,
        worker_id: str,
        batch_size: int,
        lease_seconds: int,
        now: datetime,
    ) -> list[Event]:
        """Atomically claim due RECEIVED events using FOR UPDATE SKIP LOCKED."""
        ...

    async def mark_posted(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        now: datetime,
    ) -> Event | None:
        """Lock PROCESSING row owned by worker_id and mark POSTED.

        Returns the updated Event, or None if the lease was lost.
        """
        ...

    async def release_for_retry(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        next_attempt_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        """Transition PROCESSING -> RECEIVED with backoff. Returns False if lease lost."""
        ...

    async def release_lease_unprocessed(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        now: datetime,
        reason: str = "shutdown_release",
    ) -> bool:
        """Return an unprocessed claimed event to RECEIVED and decrement attempts."""
        ...

    async def move_to_dlq(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        error: str,
        now: datetime,
    ) -> Event | None:
        """Transition PROCESSING -> DLQ. Returns Event or None if lease lost."""
        ...

    async def reap_expired(self, *, now: datetime) -> int:
        """Return PROCESSING events with expired leases back to RECEIVED."""
        ...

    async def reset_for_replay(
        self,
        *,
        event_id: UUID,
        now: datetime,
    ) -> bool:
        """Reset a DLQ event to RECEIVED with attempts=0 for replay."""
        ...

    async def get(self, event_id: UUID) -> Event | None:
        """Fetch a single event by UUID."""
        ...

    async def get_by_key(self, idempotency_key: str) -> Event | None:
        """Fetch a single event by idempotency key."""
        ...

    async def list_transitions(self, event_id: UUID) -> list[EventTransition]:
        """Return ordered timeline transitions for an event."""
        ...

    async def list_events(
        self,
        *,
        status: EventStatus | None = None,
        event_type: EventType | None = None,
        account: str | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        cursor_received_at: datetime | None = None,
        cursor_id: UUID | None = None,
        limit: int = 50,
    ) -> list[Event]:
        """List events with filters and stable keyset pagination."""
        ...

    async def count_pending(self) -> int:
        """Count RECEIVED events awaiting processing."""
        ...

    async def record_transition(
        self,
        *,
        event_id: UUID,
        from_status: EventStatus | None,
        to_status: EventStatus,
        reason: str | None,
        worker_id: str | None,
        at: datetime,
    ) -> None:
        """Append a state transition row for event timeline."""
        ...


class LedgerRepo(Protocol):
    """Append-only double-entry ledger repository."""

    async def post_entries(
        self,
        *,
        event_id: UUID,
        payer_account: str,
        payee_account: str,
        amount_minor: int,
        currency: str,
        created_at: datetime,
    ) -> tuple[LedgerEntry, LedgerEntry]:
        """Insert balanced DEBIT (payer) and CREDIT (payee) rows."""
        ...

    async def list_for_event(self, event_id: UUID) -> list[LedgerEntry]:
        """Return ledger entries belonging to an event."""
        ...

    async def sum_by_direction(self) -> dict[Direction, int]:
        """Return total minor units posted per direction."""
        ...


class DLQRepo(Protocol):
    """Dead-letter queue persistence contract."""

    async def insert(
        self,
        *,
        event_id: UUID,
        error: str,
        attempts: int,
        failed_at: datetime,
    ) -> DLQRecord:
        """Insert a new DLQ record."""
        ...

    async def list_dlq(
        self,
        *,
        replay_result: ReplayResult | None = None,
        only_unreplayed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DLQRecord]:
        """List DLQ records with optional filtering."""
        ...

    async def mark_replayed(
        self,
        *,
        event_ids: Sequence[UUID],
        now: datetime,
    ) -> list[UUID]:
        """Mark latest DLQ rows for the given events as replayed."""
        ...

    async def record_replay_outcome(
        self,
        *,
        event_id: UUID,
        result: ReplayResult,
    ) -> None:
        """Record SUCCESS or FAILED on the latest replayed DLQ row."""
        ...

    async def count(self) -> int:
        """Return total DLQ rows with pending resolution."""
        ...


class ReconRepo(Protocol):
    """Reconciliation run, settlement records, and mismatch persistence."""

    async def find_by_source_hash(
        self,
        source_name: str,
        file_sha256: str,
    ) -> ReconciliationRun | None:
        """Check if a settlement file hash was already reconciled."""
        ...

    async def create_run(
        self,
        *,
        run_id: UUID,
        source_name: str,
        file_sha256: str,
        as_of: datetime,
        started_at: datetime,
    ) -> ReconciliationRun:
        """Create a RUNNING reconciliation run."""
        ...

    async def insert_settlement_chunk(
        self,
        *,
        run_id: UUID,
        rows: Sequence[SettlementRow],
    ) -> int:
        """Bulk insert a chunk of settlement records."""
        ...

    async def compute_matches_and_mismatches(
        self,
        *,
        run_id: UUID,
        as_of: datetime,
        tolerance_hours: int,
        now: datetime,
    ) -> tuple[int, int]:
        """Run SQL FULL OUTER JOIN matching and insert mismatches.

        Returns (total_matched, total_mismatch).
        """
        ...

    async def finish_run(
        self,
        *,
        run_id: UUID,
        status: ReconStatus,
        total_matched: int,
        total_mismatch: int,
        finished_at: datetime,
    ) -> None:
        """Mark a run COMPLETED or FAILED with counts."""
        ...

    async def get_run(self, run_id: UUID) -> ReconciliationRun | None:
        """Fetch reconciliation run summary."""
        ...

    async def list_runs(self, limit: int = 50) -> list[ReconciliationRun]:
        """List recent reconciliation runs."""
        ...

    async def list_mismatches(
        self,
        *,
        run_id: UUID,
        mismatch_type: MismatchType | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Mismatch]:
        """List mismatches for a run, joined with any anomaly scores."""
        ...

    async def mismatch_counts_by_type(self, run_id: UUID) -> dict[str, int]:
        """Return mismatch counts grouped by mismatch_type."""
        ...


class StatsRepo(Protocol):
    """Read-heavy metrics, heartbeats, runtime settings, and ML tables."""

    async def upsert_heartbeat(self, hb: WorkerHeartbeat) -> None:
        """Upsert live worker heartbeat."""
        ...

    async def list_heartbeats(self) -> list[WorkerHeartbeat]:
        """List all known worker heartbeats."""
        ...

    async def insert_snapshot(self, snapshot: MetricsSnapshot) -> None:
        """Persist a metrics snapshot row."""
        ...

    async def get_overview(self, *, now: datetime) -> dict[str, Any]:
        """Compute live overview KPIs from PostgreSQL."""
        ...

    async def get_timeseries(self, *, window_minutes: int, now: datetime) -> list[dict[str, Any]]:
        """Return bucketed timeseries from metrics_snapshots."""
        ...

    async def get_setting(self, key: str) -> dict[str, Any] | None:
        """Read runtime setting JSON value."""
        ...

    async def set_setting(self, key: str, value: dict[str, Any], now: datetime) -> None:
        """Upsert runtime setting JSON value."""
        ...

    async def list_unscored_mismatches(self, limit: int = 5000) -> list[dict[str, Any]]:
        """Return mismatches needing anomaly scoring with joined features."""
        ...

    async def list_all_mismatches_for_ml(self) -> list[dict[str, Any]]:
        """Return all mismatches with features and optional evaluation labels."""
        ...

    async def insert_anomaly_scores(self, scores: Sequence[AnomalyScoreRecord]) -> int:
        """Insert computed anomaly scores."""
        ...

    async def list_anomaly_scores(
        self,
        *,
        only_anomalies: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """List scored mismatches with metadata."""
        ...

    async def insert_drift_report(self, report: DriftReportRecord) -> DriftReportRecord:
        """Store a computed PSI drift report."""
        ...

    async def list_drift_reports(self, limit: int = 120) -> list[DriftReportRecord]:
        """List recent drift reports."""
        ...

    async def get_drift_feature_values(
        self,
        *,
        baseline_start: datetime,
        baseline_end: datetime,
        current_start: datetime,
        current_end: datetime,
    ) -> dict[str, tuple[list[float], list[float]]]:
        """Return (baseline, current) numeric arrays for drift features."""
        ...

    async def insert_anomaly_label(
        self,
        *,
        event_id: UUID | None,
        mismatch_id: int | None,
        label: int,
        kind: str,
        created_at: datetime,
    ) -> None:
        """Store ground-truth synthetic anomaly label (evaluation only)."""
        ...
