"""Claimer task polling PostgreSQL with FOR UPDATE SKIP LOCKED into a bounded queue."""

from __future__ import annotations

import asyncio
import random

from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.domain.models import Event
from ledgerflow.observability.logging import get_logger
from ledgerflow.observability.metrics import QUEUE_DEPTH_GAUGE

logger = get_logger(__name__)


class EventClaimer:
    """Pulls batches from PostgreSQL and pushes into a bounded asyncio.Queue (backpressure)."""

    def __init__(
        self,
        claim_use_case: ClaimEvents,
        queue: asyncio.Queue[Event],
        *,
        worker_id: str,
        batch_size: int = 20,
        idle_sleep_seconds: float = 0.2,
    ) -> None:
        self._claim = claim_use_case
        self._queue = queue
        self._worker_id = worker_id
        self._batch_size = batch_size
        self._idle_sleep = idle_sleep_seconds
        self._rng = random.Random()

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            available = self._queue.maxsize - self._queue.qsize()
            if available <= 0:
                QUEUE_DEPTH_GAUGE.set(self._queue.qsize())
                await asyncio.sleep(0.05)
                continue

            try:
                batch = await self._claim.execute(
                    worker_id=self._worker_id,
                    batch_size=min(self._batch_size, max(1, available)),
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("claimer_db_error", worker_id=self._worker_id, error=str(exc))
                await asyncio.sleep(min(2.0, self._idle_sleep * 5))
                continue

            if not batch:
                jitter = self._rng.uniform(0.0, self._idle_sleep * 0.5)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=self._idle_sleep + jitter)
                except TimeoutError:
                    pass
                continue

            for ev in batch:
                # put() blocks if queue is full, enforcing natural backpressure
                await self._queue.put(ev)
                QUEUE_DEPTH_GAUGE.set(self._queue.qsize())
