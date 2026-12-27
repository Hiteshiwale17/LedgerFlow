"""Claim batch of due RECEIVED events with worker lease."""

from __future__ import annotations

from collections.abc import Callable

from ledgerflow.domain.models import Event
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class ClaimEvents:
    """Atomically claims due events for processing by a specific worker."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        *,
        batch_size: int = 20,
        lease_seconds: int = 30,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._batch_size = batch_size
        self._lease_seconds = lease_seconds

    async def execute(self, worker_id: str, *, batch_size: int | None = None) -> list[Event]:
        async with self._uow_factory() as uow:
            events = await uow.events.claim_batch(
                worker_id=worker_id,
                batch_size=batch_size or self._batch_size,
                lease_seconds=self._lease_seconds,
                now=self._clock.now(),
            )
            await uow.commit()
        return events
