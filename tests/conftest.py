"""Shared test fixtures including FakeUnitOfWork and real Postgres helpers."""

from __future__ import annotations

import os
from datetime import datetime
from types import TracebackType
from typing import Any, Self
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.adapters.postgres.engine import create_engine, create_session_factory
from ledgerflow.config import normalize_database_url
from ledgerflow.domain.enums import (
    Direction,
    EventStatus,
    EventType,
)
from ledgerflow.domain.models import (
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
    WorkerHeartbeat,
)


class FakeEventRepo:
    def __init__(self, store: dict[str, Any]) -> None:
        self._s = store

    async def insert_if_absent(self, new_event: NewEvent) -> InsertResult:
        if new_event.idempotency_key in self._s["idem"]:
            rec = self._s["idem"][new_event.idempotency_key]
            if rec["request_hash"] == new_event.request_hash:
                return InsertResult("duplicate_same", rec["event_id"], rec["response"])
            return InsertResult("duplicate_conflict", rec["event_id"], rec["response"])

        ev = Event(
            id=new_event.id,
            idempotency_key=new_event.idempotency_key,
            event_type=new_event.event_type,
            payer_account=new_event.payer_account,
            payee_account=new_event.payee_account,
            amount_minor=new_event.amount_minor,
            currency=new_event.currency,
            payload=new_event.payload,
            status=EventStatus.RECEIVED,
            attempts=0,
            next_attempt_at=new_event.received_at,
            last_error=None,
            locked_by=None,
            locked_until=None,
            version=0,
            received_at=new_event.received_at,
            processed_at=None,
        )
        self._s["events"][ev.id] = ev
        resp = {"event_id": str(ev.id), "status": EventStatus.RECEIVED.value}
        self._s["idem"][ev.idempotency_key] = {
            "event_id": ev.id,
            "request_hash": new_event.request_hash,
            "response": resp,
        }
        await self.record_transition(
            event_id=ev.id,
            from_status=None,
            to_status=EventStatus.RECEIVED,
            reason="ingested",
            worker_id=None,
            at=new_event.received_at,
        )
        return InsertResult("created", ev.id, resp)

    async def claim_batch(
        self, *, worker_id: str, batch_size: int, lease_seconds: int, now: datetime
    ) -> list[Event]:
        return []

    async def mark_posted(self, *, event_id: UUID, worker_id: str, now: datetime) -> Event | None:
        return None

    async def release_for_retry(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        next_attempt_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        return False

    async def release_lease_unprocessed(
        self, *, event_id: UUID, worker_id: str, now: datetime, reason: str = "shutdown_release"
    ) -> bool:
        return False

    async def move_to_dlq(
        self, *, event_id: UUID, worker_id: str, error: str, now: datetime
    ) -> Event | None:
        return None

    async def reap_expired(self, *, now: datetime) -> int:
        return 0

    async def reset_for_replay(self, *, event_id: UUID, now: datetime) -> bool:
        return False

    async def get(self, event_id: UUID) -> Event | None:
        return self._s["events"].get(event_id)

    async def get_by_key(self, idempotency_key: str) -> Event | None:
        for ev in self._s["events"].values():
            if ev.idempotency_key == idempotency_key:
                return ev
        return None

    async def list_transitions(self, event_id: UUID) -> list[EventTransition]:
        return [t for t in self._s["transitions"] if t.event_id == event_id]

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
        rows = list(self._s["events"].values())
        if status:
            rows = [r for r in rows if r.status == status]
        return rows[:limit]

    async def count_pending(self) -> int:
        return sum(1 for ev in self._s["events"].values() if ev.status == EventStatus.RECEIVED)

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
        self._s["transitions"].append(
            EventTransition(
                id=len(self._s["transitions"]) + 1,
                event_id=event_id,
                from_status=from_status,
                to_status=to_status,
                reason=reason,
                worker_id=worker_id,
                at=at,
            )
        )


class FakeLedgerRepo:
    async def post_entries(self, **kwargs: Any) -> tuple[LedgerEntry, LedgerEntry]:
        raise NotImplementedError

    async def list_for_event(self, event_id: UUID) -> list[LedgerEntry]:
        return []

    async def sum_by_direction(self) -> dict[Direction, int]:
        return {Direction.DEBIT: 0, Direction.CREDIT: 0}


class FakeDLQRepo:
    async def insert(self, **kwargs: Any) -> DLQRecord:
        raise NotImplementedError

    async def list_dlq(self, **kwargs: Any) -> list[DLQRecord]:
        return []

    async def mark_replayed(self, **kwargs: Any) -> list[UUID]:
        return []

    async def record_replay_outcome(self, **kwargs: Any) -> None:
        return None

    async def count(self) -> int:
        return 0


class FakeReconRepo:
    async def find_by_source_hash(
        self, source_name: str, file_sha256: str
    ) -> ReconciliationRun | None:
        return None

    async def create_run(self, **kwargs: Any) -> ReconciliationRun:
        raise NotImplementedError

    async def insert_settlement_chunk(self, **kwargs: Any) -> int:
        return 0

    async def compute_matches_and_mismatches(self, **kwargs: Any) -> tuple[int, int]:
        return (0, 0)

    async def finish_run(self, **kwargs: Any) -> None:
        return None

    async def get_run(self, run_id: UUID) -> ReconciliationRun | None:
        return None

    async def list_runs(self, limit: int = 50) -> list[ReconciliationRun]:
        return []

    async def list_mismatches(self, **kwargs: Any) -> list[Mismatch]:
        return []

    async def mismatch_counts_by_type(self, run_id: UUID) -> dict[str, int]:
        return {}


class FakeStatsRepo:
    async def upsert_heartbeat(self, hb: WorkerHeartbeat) -> None:
        return None

    async def list_heartbeats(self) -> list[WorkerHeartbeat]:
        return []

    async def insert_snapshot(self, snapshot: MetricsSnapshot) -> None:
        return None

    async def get_overview(self, *, now: datetime) -> dict[str, Any]:
        return {}

    async def get_timeseries(self, *, window_minutes: int, now: datetime) -> list[dict[str, Any]]:
        return []

    async def get_setting(self, key: str) -> dict[str, Any] | None:
        return None

    async def set_setting(self, key: str, value: dict[str, Any], now: datetime) -> None:
        return None

    async def list_unscored_mismatches(self, limit: int = 5000) -> list[dict[str, Any]]:
        return []

    async def list_all_mismatches_for_ml(self) -> list[dict[str, Any]]:
        return []

    async def insert_anomaly_scores(self, scores: Any) -> int:
        return 0

    async def list_anomaly_scores(self, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def insert_drift_report(self, report: DriftReportRecord) -> DriftReportRecord:
        return report

    async def list_drift_reports(self, limit: int = 120) -> list[DriftReportRecord]:
        return []

    async def get_drift_feature_values(
        self, **kwargs: Any
    ) -> dict[str, tuple[list[float], list[float]]]:
        return {}

    async def insert_anomaly_label(self, **kwargs: Any) -> None:
        return None


class FakeUnitOfWork:
    """In-memory UnitOfWork for fast isolated unit tests."""

    def __init__(self, store: dict[str, Any] | None = None) -> None:
        self.store = store if store is not None else {"events": {}, "idem": {}, "transitions": []}
        self.committed = False
        self.events = FakeEventRepo(self.store)
        self.ledger = FakeLedgerRepo()
        self.dlq = FakeDLQRepo()
        self.recon = FakeReconRepo()
        self.stats = FakeStatsRepo()

    async def __aenter__(self) -> Self:
        self.committed = False
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            self.committed = False

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.committed = False


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def fake_store() -> dict[str, Any]:
    return {"events": {}, "idem": {}, "transitions": []}


@pytest.fixture
async def pg_engine() -> Any:
    """Provide real Postgres engine when TEST_DATABASE_URL is configured and reachable."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set; skipping PostgreSQL integration test")
    eng: AsyncEngine = create_engine(normalize_database_url(url), pool_size=10, max_overflow=20)
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await eng.dispose()
        pytest.skip(f"PostgreSQL test database unreachable: {exc}")
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest.fixture
def pg_session_factory(pg_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(pg_engine)
