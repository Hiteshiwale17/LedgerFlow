"""Concurrent worker pool consuming from bounded queue with semaphore and per-event timeout."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from ledgerflow.application.handle_failure import HandleFailure
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.domain.models import Event
from ledgerflow.observability.context import event_id_var, worker_id_var
from ledgerflow.observability.logging import get_logger
from ledgerflow.observability.metrics import QUEUE_DEPTH_GAUGE
from ledgerflow.ports.processor import EventProcessor

logger = get_logger(__name__)


class WorkerPool:
    """Runs N concurrent consumer tasks bounded by a DB semaphore."""

    def __init__(
        self,
        *,
        queue: asyncio.Queue[Event],
        processor: EventProcessor,
        post_use_case: PostToLedger,
        failure_use_case: HandleFailure,
        worker_id: str,
        concurrency: int = 8,
        event_timeout_seconds: float = 15.0,
        on_processed: Callable[[], None] | None = None,
    ) -> None:
        self._queue = queue
        self._processor = processor
        self._post = post_use_case
        self._failure = failure_use_case
        self._worker_id = worker_id
        self._concurrency = concurrency
        self._timeout = event_timeout_seconds
        self._db_semaphore = asyncio.Semaphore(max(1, concurrency))
        self._on_processed = on_processed

    async def process_one(self, event: Event) -> str:
        """Process a single claimed event safely without killing the worker task."""
        e_tok = event_id_var.set(str(event.id))
        w_tok = worker_id_var.set(self._worker_id)
        try:
            try:
                async with asyncio.timeout(self._timeout):
                    await self._processor.process(event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                async with self._db_semaphore:
                    outcome = await self._failure.execute(
                        event,
                        worker_id=self._worker_id,
                        error=exc,
                    )
                if self._on_processed:
                    self._on_processed()
                return outcome

            async with self._db_semaphore:
                posted = await self._post.execute(event, worker_id=self._worker_id)
            if self._on_processed:
                self._on_processed()
            return "posted" if posted else "lease_lost"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                "worker_unexpected_error",
                worker_id=self._worker_id,
                event_id=str(event.id),
                error=str(exc),
            )
            return "error"
        finally:
            event_id_var.reset(e_tok)
            worker_id_var.reset(w_tok)

    async def _worker_loop(self, idx: int, stop_event: asyncio.Event) -> None:
        while True:
            if stop_event.is_set() and self._queue.empty():
                return
            try:
                event = await asyncio.wait_for(self._queue.get(), timeout=0.25)
            except TimeoutError:
                continue
            try:
                await self.process_one(event)
            finally:
                self._queue.task_done()
                QUEUE_DEPTH_GAUGE.set(self._queue.qsize())

    async def run(self, stop_event: asyncio.Event) -> None:
        tasks = [
            asyncio.create_task(
                self._worker_loop(i, stop_event),
                name=f"worker-{self._worker_id}-{i}",
            )
            for i in range(self._concurrency)
        ]
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
