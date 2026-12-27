"""Statistics and overview KPIs use case."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork

WINDOW_MAP: dict[str, int] = {
    "15m": 15,
    "1h": 60,
    "24h": 1440,
}


class GetStats:
    """Provides real-time KPI overview and historical timeseries from PostgreSQL."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def overview(self) -> dict[str, Any]:
        async with self._uow_factory() as uow:
            return await uow.stats.get_overview(now=self._clock.now())

    async def timeseries(self, window: str = "15m") -> list[dict[str, Any]]:
        minutes = WINDOW_MAP.get(window, 15)
        async with self._uow_factory() as uow:
            return await uow.stats.get_timeseries(window_minutes=minutes, now=self._clock.now())
