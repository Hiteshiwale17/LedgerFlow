"""Periodic lease reaper task recovering expired PROCESSING leases."""

from __future__ import annotations

import asyncio

from ledgerflow.application.reap_leases import ReapLeases
from ledgerflow.observability.logging import get_logger

logger = get_logger(__name__)


class LeaseReaper:
    """Periodically calls ReapLeases until stop_event is set."""

    def __init__(self, reap_use_case: ReapLeases, *, interval_seconds: float = 10.0) -> None:
        self._reap = reap_use_case
        self._interval = interval_seconds

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                reaped = await self._reap.execute()
                if reaped > 0:
                    logger.info("leases_reaped", count=reaped)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("reaper_error", error=str(exc))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self._interval)
            except TimeoutError:
                pass
