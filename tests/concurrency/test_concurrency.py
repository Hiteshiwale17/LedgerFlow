"""Concurrency tests: 50 identical/conflicting calls, worker exclusivity, lease takeover."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.application.reap_leases import ReapLeases
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.interfaces.api.app import create_app


def _cfg() -> Settings:
    url = os.environ["TEST_DATABASE_URL"]
    return Settings(database_url=url, test_database_url=url, admin_key="", worker_embedded=False)


@pytest.mark.concurrency
async def test_50_identical_concurrent_requests_create_one_event(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)
    key = f"conc-same-{uuid4().hex}"
    body = {
        "event_type": "PAYMENT",
        "payer_account": "aarav.1@okaxis",
        "payee_account": "swiggy@okhdfcbank",
        "amount_minor": 12345,
    }
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            responses = await asyncio.gather(
                *[
                    client.post("/v1/events", json=body, headers={"Idempotency-Key": key})
                    for _ in range(50)
                ]
            )
        codes = [r.status_code for r in responses]
        assert codes.count(202) == 1
        assert codes.count(200) == 49
        event_ids = {r.json()["event_id"] for r in responses}
        assert len(event_ids) == 1

        async with pg_engine.connect() as conn:
            cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM events WHERE idempotency_key = :k"), {"k": key}
                )
            ).scalar_one()
            assert cnt == 1
    finally:
        await container.close()


@pytest.mark.concurrency
async def test_50_conflicting_concurrent_requests_one_winner(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)
    key = f"conc-diff-{uuid4().hex}"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            responses = await asyncio.gather(
                *[
                    client.post(
                        "/v1/events",
                        json={
                            "event_type": "PAYMENT",
                            "payer_account": "aarav.1@okaxis",
                            "payee_account": "swiggy@okhdfcbank",
                            "amount_minor": 1000 + i,
                        },
                        headers={"Idempotency-Key": key},
                    )
                    for i in range(50)
                ]
            )
        codes = [r.status_code for r in responses]
        assert codes.count(202) == 1
        assert codes.count(409) == 49
    finally:
        await container.close()


@pytest.mark.concurrency
async def test_two_workers_no_overlap_and_balanced_ledger(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    container = build_container(cfg)
    prefix = f"nw-{uuid4().hex[:6]}"
    try:
        for i in range(40):
            await container.ingest.execute(
                IngestRequest(
                    idempotency_key=f"{prefix}-{i}",
                    event_type=EventType.PAYMENT,
                    payer_account="alice@okaxis",
                    payee_account="swiggy@okhdfcbank",
                    amount_minor=1000 * (i + 1),
                )
            )

        claim = ClaimEvents(container.uow, container.clock, batch_size=10, lease_seconds=30)
        post = PostToLedger(container.uow, container.clock)
        claimed_by_w1: set[str] = set()
        claimed_by_w2: set[str] = set()

        async def worker(wid: str, seen: set[str]) -> None:
            while True:
                batch = await claim.execute(wid)
                if not batch:
                    return
                for ev in batch:
                    seen.add(str(ev.id))
                    await post.execute(ev, worker_id=wid)

        await asyncio.gather(
            worker("worker-A", claimed_by_w1),
            worker("worker-B", claimed_by_w2),
        )
        # Zero overlap between the two concurrent claimers
        assert claimed_by_w1.isdisjoint(claimed_by_w2)

        async with pg_engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT
                            COALESCE(
                                SUM(le.amount_minor) FILTER (WHERE le.direction = 'DEBIT'),
                                0
                            ) AS dr,
                            COALESCE(
                                SUM(le.amount_minor) FILTER (WHERE le.direction = 'CREDIT'),
                                0
                            ) AS cr
                        FROM ledger_entries le
                        JOIN events e ON e.id = le.event_id
                        WHERE e.idempotency_key LIKE :pfx
                        """
                    ),
                    {"pfx": f"{prefix}-%"},
                )
            ).one()
        expected_total = sum(1000 * (i + 1) for i in range(40))
        assert int(row.dr) == expected_total
        assert int(row.cr) == expected_total
    finally:
        await container.close()


@pytest.mark.concurrency
async def test_lease_expiry_takeover_prevents_slow_worker_overwrite(
    pg_engine: AsyncEngine,
) -> None:
    cfg = _cfg()
    clock = FakeClock()
    container = build_container(cfg, clock=clock)
    key = f"lease-{uuid4().hex}"
    try:
        await container.ingest.execute(
            IngestRequest(
                idempotency_key=key,
                event_type=EventType.PAYMENT,
                payer_account="alice@okaxis",
                payee_account="zomato@oksbi",
                amount_minor=77700,
            )
        )
        claim = ClaimEvents(container.uow, clock, batch_size=20, lease_seconds=10)
        reap = ReapLeases(container.uow, clock)
        post = PostToLedger(container.uow, clock)

        # Worker 1 claims our event (keep draining until we find it)
        w1_events = []
        while True:
            b = await claim.execute("slow-worker", batch_size=50)
            if not b:
                break
            w1_events.extend(b)
        target = next(e for e in w1_events if e.idempotency_key == key)

        # Advance fake clock past lease expiry and run reaper
        clock.advance(seconds=15)
        reaped = await reap.execute()
        assert reaped >= 1

        # Worker 2 claims and posts successfully
        w2_events = []
        while True:
            b = await claim.execute("fast-worker", batch_size=50)
            if not b:
                break
            w2_events.extend(b)
        target_w2 = next(e for e in w2_events if e.idempotency_key == key)
        assert await post.execute(target_w2, worker_id="fast-worker") is True

        # Slow worker tries to post using its stale lease -> rejected cleanly
        assert await post.execute(target, worker_id="slow-worker") is False

        async with container.uow() as uow:
            entries = await uow.ledger.list_for_event(target.id)
        assert len(entries) == 2
        assert (entries[0].created_at - clock.now()) < timedelta(seconds=1)
    finally:
        await container.close()
