"""Worker process runner orchestrating claimer, pool, reaper, heartbeats, and snapshots."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
from collections.abc import Callable
from uuid import uuid4

from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.application.handle_failure import HandleFailure
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.application.reap_leases import ReapLeases
from ledgerflow.config import Settings
from ledgerflow.domain.models import Event, MetricsSnapshot, WorkerHeartbeat
from ledgerflow.observability.logging import get_logger
from ledgerflow.observability.metrics import counters
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.processor import EventProcessor
from ledgerflow.ports.unit_of_work import UnitOfWork
from ledgerflow.workers.claimer import EventClaimer
from ledgerflow.workers.pool import WorkerPool
from ledgerflow.workers.processor_default import DefaultEventProcessor
from ledgerflow.workers.reaper import LeaseReaper

logger = get_logger(__name__)


def generate_worker_id() -> str:
    hostname = socket.gethostname()[:24]
    return f"{hostname}-{os.getpid()}-{uuid4().hex[:6]}"


class WorkerRunner:
    """Supervises claimer, pool, reaper, heartbeat, and metrics snapshot tasks."""

    def __init__(
        self,
        *,
        settings: Settings,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        processor: EventProcessor | None = None,
        worker_id: str | None = None,
        snapshot_interval_seconds: float = 5.0,
    ) -> None:
        self.settings = settings
        self.uow_factory = uow_factory
        self.clock = clock
        self.worker_id = worker_id or generate_worker_id()
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=settings.queue_maxsize)
        self.stop_event = asyncio.Event()
        self.started_at = clock.now()
        self.processed_count = 0
        self._snapshot_interval = snapshot_interval_seconds

        self.processor: EventProcessor = processor or DefaultEventProcessor(uow_factory=uow_factory)
        self.claim_uc = ClaimEvents(
            uow_factory,
            clock,
            batch_size=settings.claim_batch_size,
            lease_seconds=settings.lease_seconds,
        )
        self.post_uc = PostToLedger(uow_factory, clock)
        self.failure_uc = HandleFailure(
            uow_factory,
            clock,
            max_attempts=settings.max_attempts,
            backoff_base_seconds=settings.backoff_base_seconds,
            backoff_cap_seconds=settings.backoff_cap_seconds,
        )
        self.reap_uc = ReapLeases(uow_factory, clock)

        self.claimer = EventClaimer(
            self.claim_uc,
            self.queue,
            worker_id=self.worker_id,
            batch_size=settings.claim_batch_size,
        )
        self.pool = WorkerPool(
            queue=self.queue,
            processor=self.processor,
            post_use_case=self.post_uc,
            failure_use_case=self.failure_uc,
            worker_id=self.worker_id,
            concurrency=settings.worker_concurrency,
            on_processed=self._inc_processed,
        )
        self.reaper = LeaseReaper(
            self.reap_uc,
            interval_seconds=settings.reaper_interval_seconds,
        )

    def _inc_processed(self) -> None:
        self.processed_count += 1

    async def _write_heartbeat_and_snapshot(self, *, include_snapshot: bool) -> None:
        now = self.clock.now()
        try:
            async with self.uow_factory() as uow:
                await uow.stats.upsert_heartbeat(
                    WorkerHeartbeat(
                        worker_id=self.worker_id,
                        started_at=self.started_at,
                        last_seen=now,
                        processed_count=self.processed_count,
                        pid=os.getpid(),
                    )
                )
                if include_snapshot:
                    ov = await uow.stats.get_overview(now=now)
                    c_snap = counters.snapshot()
                    await uow.stats.insert_snapshot(
                        MetricsSnapshot(
                            ts=now,
                            ingested=int(ov["ingested"]),
                            posted=int(ov["posted"]),
                            retried=int(ov["retries"]),
                            dlq=int(ov["dlq"]),
                            queue_depth=int(ov["queued"]) + self.queue.qsize(),
                            p50_ms=float(ov["p50_ms"]),
                            p95_ms=float(ov["p95_ms"]),
                            p99_ms=float(ov["p99_ms"]),
                            duplicates_served=max(
                                int(ov["duplicates_served"]),
                                int(c_snap["duplicates_served"]),
                            ),
                        )
                    )
                await uow.commit()
        except Exception as exc:
            logger.warning("heartbeat_snapshot_error", worker_id=self.worker_id, error=str(exc))

    async def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set():
            await self._write_heartbeat_and_snapshot(include_snapshot=True)
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=self._snapshot_interval)
            except TimeoutError:
                pass

    async def _release_remaining_queue(self) -> int:
        released = 0
        now = self.clock.now()
        while not self.queue.empty():
            try:
                ev = self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            try:
                async with self.uow_factory() as uow:
                    ok = await uow.events.release_lease_unprocessed(
                        event_id=ev.id,
                        worker_id=self.worker_id,
                        now=now,
                        reason="graceful_shutdown_release",
                    )
                    if ok:
                        released += 1
                    await uow.commit()
            finally:
                self.queue.task_done()
        return released

    def request_shutdown(self) -> None:
        logger.info("worker_shutdown_requested", worker_id=self.worker_id)
        self.stop_event.set()

    def _install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.request_shutdown)
            except NotImplementedError:
                # Windows event loops do not support add_signal_handler
                signal.signal(sig, lambda _s, _f: self.request_shutdown())

    async def run(self, *, install_signals: bool = True, drain_timeout: float = 10.0) -> None:
        if install_signals:
            self._install_signal_handlers()

        logger.info(
            "worker_started",
            worker_id=self.worker_id,
            concurrency=self.settings.worker_concurrency,
            queue_maxsize=self.settings.queue_maxsize,
        )
        await self._write_heartbeat_and_snapshot(include_snapshot=True)

        claimer_task = asyncio.create_task(self.claimer.run(self.stop_event), name="claimer")
        pool_task = asyncio.create_task(self.pool.run(self.stop_event), name="pool")
        reaper_task = asyncio.create_task(self.reaper.run(self.stop_event), name="reaper")
        hb_task = asyncio.create_task(self._heartbeat_loop(), name="heartbeat")

        try:
            await self.stop_event.wait()
            # 1. Stop claimer first
            await asyncio.wait_for(claimer_task, timeout=5.0)
            # 2. Drain in-memory queue with timeout
            try:
                await asyncio.wait_for(pool_task, timeout=drain_timeout)
            except TimeoutError:
                pool_task.cancel()
                await asyncio.gather(pool_task, return_exceptions=True)
            # 3. Release any remaining queued leases back to RECEIVED
            released = await self._release_remaining_queue()
            if released:
                logger.info("worker_released_leases", worker_id=self.worker_id, count=released)
        finally:
            for t in (claimer_task, pool_task, reaper_task, hb_task):
                if not t.done():
                    t.cancel()
            await asyncio.gather(
                claimer_task, pool_task, reaper_task, hb_task, return_exceptions=True
            )
            await self._write_heartbeat_and_snapshot(include_snapshot=True)
            logger.info(
                "worker_stopped",
                worker_id=self.worker_id,
                processed_count=self.processed_count,
            )
