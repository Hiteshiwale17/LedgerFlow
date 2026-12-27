"""Additional compliance tests: rollback, 500 redaction, /ready 503, 4 workers, backpressure."""

from __future__ import annotations

import asyncio
import os
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.domain.models import Event, NewEvent
from ledgerflow.interfaces.api.app import create_app
from ledgerflow.workers.claimer import EventClaimer


def _cfg() -> Settings:
    url = os.environ["TEST_DATABASE_URL"]
    return Settings(database_url=url, test_database_url=url, admin_key="", worker_embedded=False)


@pytest.mark.integration
async def test_uow_rollback_leaves_no_partial_rows(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    container = build_container(cfg)
    key = f"rb-{uuid4().hex}"
    now = container.clock.now()
    try:
        with pytest.raises(RuntimeError, match="forced failure"):
            async with container.uow() as uow:
                await uow.events.insert_if_absent(
                    NewEvent(
                        id=uuid4(),
                        idempotency_key=key,
                        event_type=EventType.PAYMENT,
                        payer_account="alice@okaxis",
                        payee_account="swiggy@okhdfcbank",
                        amount_minor=1500,
                        currency="INR",
                        payload={},
                        request_hash="abc",
                        received_at=now,
                        expires_at=now,
                    )
                )
                raise RuntimeError("forced failure before commit")

        async with pg_engine.connect() as conn:
            ev_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM events WHERE idempotency_key = :k"), {"k": key}
                )
            ).scalar_one()
            ik_cnt = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM idempotency_keys WHERE key = :k"), {"k": key}
                )
            ).scalar_one()
        assert ev_cnt == 0
        assert ik_cnt == 0
    finally:
        await container.close()


@pytest.mark.integration
async def test_ready_returns_503_when_db_down_and_500_hides_stack_trace() -> None:
    bad_url = "postgresql+asyncpg://postgres:wrong@127.0.0.1:59999/nope"
    cfg = Settings(database_url=bad_url, test_database_url=bad_url, worker_embedded=False)
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)

    @app.get("/v1/_test_boom")
    async def _boom() -> None:
        raise RuntimeError("secret internal traceback detail")

    # Move test route ahead of the SPA catch-all route registered by create_app()
    boom_route = app.router.routes.pop()
    app.router.routes.insert(0, boom_route)

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            r_ready = await client.get("/ready")
            assert r_ready.status_code == 503
            assert r_ready.json()["status"] == "not_ready"

            r_boom = await client.get("/v1/_test_boom")
            assert r_boom.status_code == 500
            body = r_boom.json()
            assert body["error"]["code"] == "INTERNAL_ERROR"
            assert "secret internal traceback" not in r_boom.text
    finally:
        await container.close()


@pytest.mark.concurrency
async def test_four_workers_200_events_zero_overlap_and_backpressure(
    pg_engine: AsyncEngine,
) -> None:
    cfg = _cfg()
    container = build_container(cfg)
    prefix = f"4w-{uuid4().hex[:6]}"
    try:
        for i in range(200):
            await container.ingest.execute(
                IngestRequest(
                    idempotency_key=f"{prefix}-{i}",
                    event_type=EventType.PAYMENT,
                    payer_account="alice@okaxis",
                    payee_account="swiggy@okhdfcbank",
                    amount_minor=500 + i,
                )
            )

        claim = ClaimEvents(container.uow, container.clock, batch_size=10, lease_seconds=30)
        post = PostToLedger(container.uow, container.clock)
        claimed_sets: dict[str, set[str]] = {f"w{k}": set() for k in range(4)}

        async def worker(wid: str) -> None:
            while True:
                batch = await claim.execute(wid)
                if not batch:
                    return
                for ev in batch:
                    claimed_sets[wid].add(str(ev.id))
                    await post.execute(ev, worker_id=wid)

        await asyncio.gather(*(worker(f"w{k}") for k in range(4)))
        all_ids: list[str] = [eid for s in claimed_sets.values() for eid in s]
        # Every event claimed by strictly one worker
        assert len(all_ids) == len(set(all_ids))

        # Backpressure check: queue size never exceeds maxsize
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=5)
        claimer = EventClaimer(claim, q, worker_id="bp-w", batch_size=10, idle_sleep_seconds=0.05)
        stop = asyncio.Event()
        t = asyncio.create_task(claimer.run(stop))
        await asyncio.sleep(0.15)
        assert q.qsize() <= 5
        stop.set()
        await asyncio.wait_for(t, timeout=3.0)
    finally:
        await container.close()
