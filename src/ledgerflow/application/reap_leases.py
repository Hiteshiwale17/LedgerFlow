"""Lease reaper use case returning crashed workers' events to RECEIVED."""

from __future__ import annotations

from collections.abc import Callable

from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class ReapLeases:
    """Reclaims PROCESSING events whose locked_until timestamp has expired."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self) -> int:
        async with self._uow_factory() as uow:
            count = await uow.events.reap_expired(now=self._clock.now())
            await uow.commit()
        return count
