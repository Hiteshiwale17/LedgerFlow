"""Server-Sent Events live stream using a single shared fan-out broadcaster."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from sse_starlette.sse import EventSourceResponse

from ledgerflow.container import Container
from ledgerflow.interfaces.api.deps import get_container
from ledgerflow.observability.logging import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["stream"])


class StreamBroadcaster:
    """One shared DB polling loop broadcasting JSON updates to all SSE subscribers."""

    def __init__(self, container: Container, interval_seconds: float = 1.0) -> None:
        self._container = container
        self._interval = interval_seconds
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._loop(), name="sse-broadcaster")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._subscribers.clear()

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=5)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    async def _collect_payload(self) -> dict[str, Any]:
        overview = await self._container.stats.overview()
        sim = self._container.simulator.status()
        async with self._container.uow() as uow:
            recent = await uow.events.list_events(limit=8)
        return {
            "overview": overview,
            "simulator": {
                "running": sim["running"],
                "paused": sim["paused"],
                "sent": sim["sent"],
                "created": sim["created"],
                "duplicates_blocked": sim["duplicates_blocked"],
                "rejected": sim["rejected"],
                "elapsed_seconds": sim["elapsed_seconds"],
            },
            "recent_events": [
                {
                    "id": str(ev.id),
                    "idempotency_key": ev.idempotency_key,
                    "status": ev.status.value,
                    "amount_minor": ev.amount_minor,
                    "payer_account": ev.payer_account,
                    "payee_account": ev.payee_account,
                }
                for ev in recent
            ],
        }

    async def _loop(self) -> None:
        while not self._stop.is_set():
            if self._subscribers:
                try:
                    data = json.dumps(await self._collect_payload())
                    for q in list(self._subscribers):
                        if q.full():
                            try:
                                q.get_nowait()
                            except asyncio.QueueEmpty:
                                pass
                        try:
                            q.put_nowait(data)
                        except asyncio.QueueFull:
                            pass
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("sse_broadcast_error", error=str(exc))
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                pass


@router.get("/stream")
async def live_stream(
    request: Request,
    container: Container = Depends(get_container),
) -> EventSourceResponse:
    """Push live KPIs, queue depth, simulator status, and recent events every 1s."""
    broadcaster: StreamBroadcaster = request.app.state.broadcaster
    queue = broadcaster.subscribe()

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        try:
            # Send immediate snapshot on connect so UI does not wait 1s
            try:
                initial = await broadcaster._collect_payload()
                yield {"event": "update", "data": json.dumps(initial)}
            except Exception:
                pass
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=2.0)
                    yield {"event": "update", "data": msg}
                except TimeoutError:
                    yield {"event": "ping", "data": "{}"}
        finally:
            broadcaster.unsubscribe(queue)

    return EventSourceResponse(event_generator())
