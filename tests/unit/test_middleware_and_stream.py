"""Unit tests for StreamBroadcaster fan-out, rate limiter, and body-size middleware."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from ledgerflow.domain.enums import EventStatus, EventType
from ledgerflow.domain.models import Event
from ledgerflow.interfaces.api.middleware import MaxBodySizeMiddleware, TokenBucketRateLimiter
from ledgerflow.interfaces.api.routers.stream import StreamBroadcaster


class _FakeStatsSvc:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def overview(self) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("stats down")
        return {"ingested": 5, "posted": 4}


class _FakeSim:
    def status(self) -> dict[str, Any]:
        return {
            "running": True,
            "paused": False,
            "sent": 5,
            "created": 4,
            "duplicates_blocked": 1,
            "rejected": 0,
            "elapsed_seconds": 1.2,
        }


class _FakeEventsRepo:
    async def list_events(self, *, limit: int = 8) -> list[Event]:
        now = datetime.now(UTC)
        return [
            Event(
                id=uuid4(),
                idempotency_key="sse-k1",
                event_type=EventType.PAYMENT,
                payer_account="alice@okaxis",
                payee_account="swiggy@okhdfcbank",
                amount_minor=15000,
                currency="INR",
                payload={},
                status=EventStatus.POSTED,
                attempts=1,
                next_attempt_at=now,
                last_error=None,
                locked_by=None,
                locked_until=None,
                version=1,
                received_at=now,
                processed_at=now,
            )
        ]


class _FakeUoW:
    def __init__(self) -> None:
        self.events = _FakeEventsRepo()

    async def __aenter__(self) -> _FakeUoW:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeContainer:
    def __init__(self, *, fail: bool = False) -> None:
        self.stats = _FakeStatsSvc(fail=fail)
        self.simulator = _FakeSim()

    def uow(self) -> _FakeUoW:
        return _FakeUoW()


async def test_stream_broadcaster_fanout_drop_oldest_and_error_recovery() -> None:
    container = _FakeContainer()
    bc = StreamBroadcaster(container, interval_seconds=0.02)  # type: ignore[arg-type]
    q1 = bc.subscribe()
    q2 = bc.subscribe()
    # Pre-fill q1 to exercise full-queue drop-oldest branch
    for i in range(5):
        q1.put_nowait(f"old-{i}")

    bc.start()
    await asyncio.sleep(0.08)
    # Trigger transient error branch
    container.stats.fail = True
    await asyncio.sleep(0.06)
    await bc.stop()

    assert not q2.empty()
    parsed = json.loads(q2.get_nowait())
    assert parsed["overview"]["ingested"] == 5
    assert parsed["recent_events"][0]["idempotency_key"] == "sse-k1"
    # Unsubscribe is idempotent
    bc.unsubscribe(q1)
    bc.unsubscribe(q1)


async def test_rate_limiter_and_max_body_size_middleware() -> None:
    app = FastAPI()
    app.add_middleware(MaxBodySizeMiddleware, max_bytes=32)
    app.add_middleware(TokenBucketRateLimiter, rate_per_second=1.0)

    @app.post("/v1/events")
    async def ingest() -> dict[str, bool]:
        return {"ok": True}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 413 on oversized body
        r_big = await client.post(
            "/v1/events",
            content=b"x" * 64,
            headers={"content-type": "application/json", "content-length": "64"},
        )
        assert r_big.status_code == 413

        # 400 on malformed Content-Length
        r_bad = await client.post(
            "/v1/events",
            content=b"{}",
            headers={"content-type": "application/json", "content-length": "abc"},
        )
        assert r_bad.status_code == 400

        # Exhaust token bucket (capacity = max(10, rate*2) = 10) -> 429 with Retry-After
        codes = [(await client.post("/v1/events", json={})).status_code for _ in range(12)]
        assert 200 in codes
        assert 429 in codes
