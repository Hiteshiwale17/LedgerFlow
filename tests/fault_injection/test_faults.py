"""Fault injection tests: poison event DLQ, retry exhaustion, DLQ replay safety."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.application.handle_failure import HandleFailure
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventStatus, EventType
from ledgerflow.domain.errors import PermanentError, RetryableError


def _cfg() -> Settings:
    url = os.environ["TEST_DATABASE_URL"]
    return Settings(
        database_url=url,
        test_database_url=url,
        max_attempts=3,
        backoff_base_seconds=1.0,
        backoff_cap_seconds=10.0,
        worker_embedded=False,
    )


@pytest.mark.fault
async def test_poison_event_goes_to_dlq_and_replay_succeeds(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    clock = FakeClock()
    container = build_container(cfg, clock=clock)
    key = f"poison-{uuid4().hex}"
    try:
        out = await container.ingest.execute(
            IngestRequest(
                idempotency_key=key,
                event_type=EventType.PAYMENT,
                payer_account="alice@okaxis",
                payee_account="swiggy@okhdfcbank",
                amount_minor=5500,
            )
        )
        claim = ClaimEvents(container.uow, clock, batch_size=50, lease_seconds=30)
        fail = HandleFailure(container.uow, clock, max_attempts=3)
        post = PostToLedger(container.uow, clock)

        # Claim until we grab our event
        claimed = None
        while True:
            b = await claim.execute("w-poison")
            if not b:
                break
            for ev in b:
                if ev.id == out.event_id:
                    claimed = ev
        assert claimed is not None

        # Permanent error sends event to DLQ on first failure
        res = await fail.execute(claimed, worker_id="w-poison", error=PermanentError("blocked"))
        assert res == "dlq"

        async with container.uow() as uow:
            ev_now = await uow.events.get(out.event_id)
        assert ev_now is not None and ev_now.status == EventStatus.DLQ

        # Replay event twice -> idempotent & safe
        replayed = await container.replay_dlq.execute(event_ids=[out.event_id])
        assert out.event_id in replayed
        assert await container.replay_dlq.execute(event_ids=[out.event_id]) == []

        # Now process succeeds and marks event POSTED with 2 ledger rows
        claimed2 = None
        while True:
            b = await claim.execute("w-recover")
            if not b:
                break
            for ev in b:
                if ev.id == out.event_id:
                    claimed2 = ev
        assert claimed2 is not None
        assert await post.execute(claimed2, worker_id="w-recover") is True

        async with container.uow() as uow:
            entries = await uow.ledger.list_for_event(out.event_id)
            assert len(entries) == 2
    finally:
        await container.close()


@pytest.mark.fault
async def test_retryable_error_exhausts_attempts_then_dlq(pg_engine: AsyncEngine) -> None:
    cfg = _cfg()
    clock = FakeClock()
    container = build_container(cfg, clock=clock)
    key = f"retry-{uuid4().hex}"
    try:
        out = await container.ingest.execute(
            IngestRequest(
                idempotency_key=key,
                event_type=EventType.PAYMENT,
                payer_account="alice@okaxis",
                payee_account="zomato@oksbi",
                amount_minor=8800,
            )
        )
        claim = ClaimEvents(container.uow, clock, batch_size=50, lease_seconds=30)
        fail = HandleFailure(
            container.uow,
            clock,
            max_attempts=3,
            backoff_base_seconds=1.0,
            backoff_cap_seconds=10.0,
        )

        outcomes: list[str] = []
        for _ in range(3):
            claimed = None
            while True:
                b = await claim.execute("w-retry")
                if not b:
                    break
                for ev in b:
                    if ev.id == out.event_id:
                        claimed = ev
            assert claimed is not None
            outcomes.append(
                await fail.execute(claimed, worker_id="w-retry", error=RetryableError("timeout"))
            )
            clock.advance(seconds=30)

        assert outcomes == ["retried", "retried", "dlq"]
    finally:
        await container.close()


@pytest.mark.fault
async def test_dlq_has_strictly_one_row_per_event_after_failed_replay(
    pg_engine: AsyncEngine,
) -> None:
    from sqlalchemy import text

    cfg = _cfg()
    clock = FakeClock()
    container = build_container(cfg, clock=clock)
    key = f"dlq-uniq-{uuid4().hex}"
    try:
        out = await container.ingest.execute(
            IngestRequest(
                idempotency_key=key,
                event_type=EventType.PAYMENT,
                payer_account="blocked.user@okaxis",
                payee_account="swiggy@okhdfcbank",
                amount_minor=4200,
            )
        )
        claim = ClaimEvents(container.uow, clock, batch_size=50, lease_seconds=30)
        fail = HandleFailure(container.uow, clock, max_attempts=3)

        async def claim_mine() -> object:
            while True:
                b = await claim.execute("w-dlq-uniq")
                if not b:
                    return None
                for ev in b:
                    if ev.id == out.event_id:
                        return ev

        ev1 = await claim_mine()
        assert ev1 is not None
        assert (
            await fail.execute(ev1, worker_id="w-dlq-uniq", error=PermanentError("blocked"))
            == "dlq"
        )  # type: ignore[arg-type]

        # Replay the DLQ event, then fail it AGAIN with PermanentError
        replayed = await container.replay_dlq.execute(event_ids=[out.event_id])
        assert replayed == [out.event_id]

        ev2 = await claim_mine()
        assert ev2 is not None
        assert (
            await fail.execute(ev2, worker_id="w-dlq-uniq", error=PermanentError("still blocked"))
            == "dlq"
        )  # type: ignore[arg-type]

        # Strictly 1 row in dead_letter_events, with replay_result='FAILED'
        async with pg_engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, replay_result, error FROM dead_letter_events "
                        "WHERE event_id = :eid"
                    ),
                    {"eid": out.event_id},
                )
            ).all()
        assert len(rows) == 1
        assert rows[0].replay_result == "FAILED"
        assert "still blocked" in rows[0].error
    finally:
        await container.close()
