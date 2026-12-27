"""Failure classification, backoff retry scheduling, and DLQ routing."""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import timedelta
from typing import Literal

from ledgerflow.domain.models import Event
from ledgerflow.domain.retry_policy import backoff_full_jitter, should_retry
from ledgerflow.observability.metrics import counters
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class HandleFailure:
    """Decides retry vs DLQ for a failed claimed event."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        *,
        max_attempts: int = 5,
        backoff_base_seconds: float = 1.0,
        backoff_cap_seconds: float = 60.0,
        rng: random.Random | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._max_attempts = max_attempts
        self._base = backoff_base_seconds
        self._cap = backoff_cap_seconds
        self._rng = rng or random.Random()

    async def execute(
        self,
        event: Event,
        *,
        worker_id: str,
        error: BaseException,
    ) -> Literal["retried", "dlq", "lease_lost"]:
        now = self._clock.now()
        err_msg = f"{type(error).__name__}: {error}"
        retry = should_retry(error, attempts=event.attempts, max_attempts=self._max_attempts)

        async with self._uow_factory() as uow:
            if retry:
                delay = backoff_full_jitter(
                    attempt=max(0, event.attempts - 1),
                    base=self._base,
                    cap=self._cap,
                    rng=self._rng,
                )
                ok = await uow.events.release_for_retry(
                    event_id=event.id,
                    worker_id=worker_id,
                    next_attempt_at=now + timedelta(seconds=delay),
                    error=err_msg,
                    now=now,
                )
                if not ok:
                    await uow.rollback()
                    return "lease_lost"
                await uow.commit()
                counters.inc_retried()
                return "retried"

            dlq_event = await uow.events.move_to_dlq(
                event_id=event.id,
                worker_id=worker_id,
                error=err_msg,
                now=now,
            )
            if dlq_event is None:
                await uow.rollback()
                return "lease_lost"

            await uow.dlq.insert(
                event_id=dlq_event.id,
                error=err_msg,
                attempts=dlq_event.attempts,
                failed_at=now,
            )
            await uow.commit()

        counters.inc_dlq()
        return "dlq"
