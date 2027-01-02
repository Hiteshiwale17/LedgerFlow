"""Focused unit tests for worker edge paths, runner snapshots, and simulator pause/errors."""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.application.ingest_event import IngestEvent
from ledgerflow.application.simulator import SimulatorConfig, TrafficSimulator
from ledgerflow.config import Settings
from ledgerflow.domain.enums import EventStatus, EventType
from ledgerflow.domain.errors import ConflictError, OverloadError, PermanentError, RetryableError
from ledgerflow.domain.models import Event
from ledgerflow.generator.events import BLOCKED_ACCOUNTS
from ledgerflow.workers.claimer import EventClaimer
from ledgerflow.workers.pool import WorkerPool
from ledgerflow.workers.processor_default import DefaultEventProcessor
from ledgerflow.workers.reaper import LeaseReaper
from ledgerflow.workers.runner import WorkerRunner, generate_worker_id


def _make_event(
    *,
    payer: str = "alice@okaxis",
    payee: str = "swiggy@okhdfcbank",
    amount_minor: int = 10000,
) -> Event:
    now = datetime.now(UTC)
    return Event(
        id=uuid4(),
        idempotency_key=f"k-{uuid4().hex[:8]}",
        event_type=EventType.PAYMENT,
        payer_account=payer,
        payee_account=payee,
        amount_minor=amount_minor,
        currency="INR",
        payload={},
        status=EventStatus.PROCESSING,
        attempts=1,
        next_attempt_at=now,
        last_error=None,
        locked_by="w1",
        locked_until=now,
        version=1,
        received_at=now,
        processed_at=None,
    )


class _FakeStatsRepo:
    def __init__(self, setting: dict[str, Any] | None = None, *, fail: bool = False) -> None:
        self.setting = setting
        self.fail = fail
        self.heartbeats: list[Any] = []
        self.snapshots: list[Any] = []
        self.saved_settings: list[tuple[str, dict[str, Any]]] = []

    async def get_setting(self, key: str) -> dict[str, Any] | None:
        if self.fail:
            raise RuntimeError("settings unavailable")
        return self.setting

    async def set_setting(self, key: str, value: dict[str, Any], *, now: datetime) -> None:
        if self.fail:
            raise RuntimeError("settings unavailable")
        self.saved_settings.append((key, value))

    async def upsert_heartbeat(self, hb: Any) -> None:
        if self.fail:
            raise RuntimeError("db down")
        self.heartbeats.append(hb)

    async def get_overview(self, *, now: datetime) -> dict[str, Any]:
        return {
            "ingested": 10,
            "posted": 8,
            "retries": 1,
            "dlq": 1,
            "queued": 2,
            "p50_ms": 12.0,
            "p95_ms": 30.0,
            "p99_ms": 50.0,
            "duplicates_served": 3,
        }

    async def insert_snapshot(self, snap: Any) -> None:
        self.snapshots.append(snap)


class _MinimalUoW:
    def __init__(self, stats: _FakeStatsRepo) -> None:
        self.stats = stats
        self.committed = False

    async def __aenter__(self) -> _MinimalUoW:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None


async def test_default_processor_validation_and_chaos_cache() -> None:
    proc = DefaultEventProcessor()
    with pytest.raises(PermanentError, match="Invalid UPI"):
        await proc.process(_make_event(payer="not-a-upi"))
    with pytest.raises(PermanentError, match="Non-positive"):
        await proc.process(_make_event(amount_minor=0))
    blocked = next(iter(BLOCKED_ACCOUNTS))
    with pytest.raises(PermanentError, match="Blocked account"):
        await proc.process(_make_event(payer=blocked))

    # Chaos rates loaded from runtime_settings and cached within TTL
    stats = _FakeStatsRepo(setting={"retryable_failure_rate": 0.99, "permanent_failure_rate": 0.0})
    proc_chaos = DefaultEventProcessor(
        uow_factory=lambda: _MinimalUoW(stats),  # type: ignore[arg-type, return-value]
        cache_ttl_seconds=60.0,
        rng=random.Random(1),
    )
    with pytest.raises(RetryableError):
        await proc_chaos.process(_make_event())
    # Second call uses cache (no DB error even if stats flips to fail)
    stats.fail = True
    with pytest.raises(RetryableError):
        await proc_chaos.process(_make_event())

    # None setting falls back to defaults; DB failure does not crash process()
    stats_none = _FakeStatsRepo(setting=None)
    proc_none = DefaultEventProcessor(
        uow_factory=lambda: _MinimalUoW(stats_none),  # type: ignore[arg-type, return-value]
        cache_ttl_seconds=0.0,
    )
    await proc_none.process(_make_event())

    stats_fail = _FakeStatsRepo(fail=True)
    proc_fail = DefaultEventProcessor(
        uow_factory=lambda: _MinimalUoW(stats_fail),  # type: ignore[arg-type, return-value]
        cache_ttl_seconds=0.0,
    )
    await proc_fail.process(_make_event())


async def test_claimer_backpressure_error_empty_and_enqueue() -> None:
    ev = _make_event()

    class _FakeClaim:
        def __init__(self) -> None:
            self.calls = 0

        async def execute(self, *, worker_id: str, batch_size: int) -> list[Event]:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient claim db error")
            if self.calls == 2:
                return []
            if self.calls == 3:
                return [ev]
            return []

    q: asyncio.Queue[Event] = asyncio.Queue(maxsize=1)
    # Pre-fill queue to hit available <= 0 backpressure branch
    q.put_nowait(_make_event())
    stop = asyncio.Event()
    claim_uc = _FakeClaim()
    claimer = EventClaimer(
        claim_uc,  # type: ignore[arg-type]
        q,
        worker_id="w-test",
        batch_size=5,
        idle_sleep_seconds=0.01,
    )
    task = asyncio.create_task(claimer.run(stop))
    await asyncio.sleep(0.08)
    # Drain pre-filled item so claimer proceeds through error -> empty -> enqueue
    _ = q.get_nowait()
    await asyncio.sleep(0.25)
    stop.set()
    await asyncio.wait_for(task, timeout=2.0)
    assert claim_uc.calls >= 3
    assert q.qsize() == 1


async def test_reaper_handles_count_and_db_error() -> None:
    class _FakeReap:
        def __init__(self) -> None:
            self.calls = 0

        async def execute(self) -> int:
            self.calls += 1
            if self.calls == 1:
                return 3
            if self.calls == 2:
                raise RuntimeError("reap failure")
            return 0

    stop = asyncio.Event()
    reaper = LeaseReaper(_FakeReap(), interval_seconds=0.01)  # type: ignore[arg-type]
    task = asyncio.create_task(reaper.run(stop))
    await asyncio.sleep(0.08)
    stop.set()
    await asyncio.wait_for(task, timeout=2.0)


async def test_worker_pool_error_and_unexpected_exception_branches() -> None:
    processed = 0

    def _on_done() -> None:
        nonlocal processed
        processed += 1

    class _BoomProcessor:
        async def process(self, event: Event) -> None:
            raise RetryableError("simulated timeout")

    class _FakeFailure:
        def __init__(self, *, explode: bool = False) -> None:
            self.explode = explode

        async def execute(self, event: Event, *, worker_id: str, error: Exception) -> str:
            if self.explode:
                raise RuntimeError("db crashed inside handle_failure")
            return "retried"

    class _FakePost:
        async def execute(self, event: Event, *, worker_id: str) -> bool:
            return True

    q: asyncio.Queue[Event] = asyncio.Queue(maxsize=4)
    pool_retry = WorkerPool(
        queue=q,
        processor=_BoomProcessor(),
        post_use_case=_FakePost(),  # type: ignore[arg-type]
        failure_use_case=_FakeFailure(explode=False),  # type: ignore[arg-type]
        worker_id="w-pool",
        concurrency=1,
        on_processed=_on_done,
    )
    assert await pool_retry.process_one(_make_event()) == "retried"
    assert processed == 1

    pool_err = WorkerPool(
        queue=q,
        processor=_BoomProcessor(),
        post_use_case=_FakePost(),  # type: ignore[arg-type]
        failure_use_case=_FakeFailure(explode=True),  # type: ignore[arg-type]
        worker_id="w-pool",
        concurrency=1,
    )
    assert await pool_err.process_one(_make_event()) == "error"

    # Cancellation of WorkerPool.run cleanly cancels consumer tasks
    stop = asyncio.Event()
    run_task = asyncio.create_task(pool_retry.run(stop))
    await asyncio.sleep(0.03)
    run_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run_task


async def test_runner_heartbeat_snapshot_and_id() -> None:
    wid = generate_worker_id()
    assert wid.count("-") >= 2

    stats = _FakeStatsRepo()
    cfg = Settings(worker_concurrency=1, queue_maxsize=5, claim_batch_size=5)
    runner = WorkerRunner(
        settings=cfg,
        uow_factory=lambda: _MinimalUoW(stats),  # type: ignore[arg-type, return-value]
        clock=FakeClock(),
        worker_id="w-snap",
    )
    await runner._write_heartbeat_and_snapshot(include_snapshot=True)
    assert len(stats.heartbeats) == 1
    assert len(stats.snapshots) == 1

    # DB failure during heartbeat is logged and swallowed cleanly
    stats.fail = True
    await runner._write_heartbeat_and_snapshot(include_snapshot=False)
    runner.request_shutdown()
    assert runner.stop_event.is_set()


async def test_simulator_pause_resume_stop_and_error_counters() -> None:
    stats = _FakeStatsRepo()
    clock = FakeClock()

    class _MixedIngest(IngestEvent):
        def __init__(self) -> None:
            self.n = 0

        async def execute(self, request: Any) -> Any:
            self.n += 1
            if self.n % 3 == 1:
                raise OverloadError("shed")
            if self.n % 3 == 2:
                raise ConflictError("conflict")
            raise RuntimeError("boom")

    sim = TrafficSimulator(
        _MixedIngest(),
        lambda: _MinimalUoW(stats),  # type: ignore[arg-type, return-value]
        clock,
        max_rate=50,
        max_seconds=10,
    )
    # Pause while stopped is a safe no-op
    assert sim.pause is not None
    assert (await sim.pause())["running"] is False

    await sim.start(SimulatorConfig(rate=20, duration_seconds=5, burst_mode=True))
    await asyncio.sleep(0.08)
    paused = await sim.pause()
    assert paused["paused"] is True
    frozen_elapsed = paused["elapsed_seconds"]
    await asyncio.sleep(0.08)
    assert sim.status()["elapsed_seconds"] == frozen_elapsed
    resumed = await sim.pause()
    assert resumed["paused"] is False
    await asyncio.sleep(0.08)
    stopped = await sim.stop()
    assert stopped["running"] is False
    assert stopped["shed"] + stopped["rejected"] >= 1
    assert len(stats.saved_settings) >= 2
