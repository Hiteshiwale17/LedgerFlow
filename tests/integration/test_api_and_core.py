"""End-to-end API & core workflow integration tests against real PostgreSQL."""

from __future__ import annotations

import os
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.adapters.clock import SystemClock
from ledgerflow.adapters.postgres.locks import advisory_lock
from ledgerflow.adapters.settlement_csv import InMemoryCsvSettlementSource, rows_to_csv_bytes
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import MismatchType
from ledgerflow.domain.errors import AlreadyReconciledError, AlreadyRunningError
from ledgerflow.domain.models import SettlementRow
from ledgerflow.interfaces.api.app import create_app


def _test_settings(**overrides: object) -> Settings:
    url = os.environ["TEST_DATABASE_URL"]
    params: dict[str, object] = {
        "database_url": url,
        "test_database_url": url,
        "admin_key": "",
        "enable_docs": True,
        "worker_embedded": False,
    }
    params.update(overrides)
    return Settings(**params)  # type: ignore[arg-type]


@pytest.mark.integration
async def test_ingest_idempotency_validation_pagination_and_correlation(
    pg_engine: AsyncEngine,
) -> None:
    cfg = _test_settings()
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)
    key = f"api-idem-{uuid4().hex}"
    payload = {
        "event_type": "PAYMENT",
        "payer_account": "aarav.1@okaxis",
        "payee_account": "swiggy@okhdfcbank",
        "amount_minor": 49900,
        "currency": "INR",
        "payload": {"channel": "UPI"},
    }

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Missing idempotency key -> 422
            r_miss = await client.post("/v1/events", json=payload)
            assert r_miss.status_code == 422

            # Float amount rejected -> 422
            bad_float = dict(payload, amount_minor=499.5)
            r_float = await client.post(
                "/v1/events", json=bad_float, headers={"Idempotency-Key": f"flt-{uuid4().hex}"}
            )
            assert r_float.status_code == 422

            # Negative amount rejected -> 422
            bad_neg = dict(payload, amount_minor=-100)
            r_neg = await client.post(
                "/v1/events", json=bad_neg, headers={"Idempotency-Key": f"neg-{uuid4().hex}"}
            )
            assert r_neg.status_code == 422

            # Bad UPI handle rejected -> 422
            bad_acct = dict(payload, payer_account="BAD_HANDLE")
            r_acct = await client.post(
                "/v1/events", json=bad_acct, headers={"Idempotency-Key": f"act-{uuid4().hex}"}
            )
            assert r_acct.status_code == 422

            # First valid request -> 202
            cid = f"corr-{uuid4().hex}"
            r1 = await client.post(
                "/v1/events",
                json=payload,
                headers={"Idempotency-Key": key, "X-Correlation-ID": cid},
            )
            assert r1.status_code == 202
            assert r1.headers["X-Correlation-ID"] == cid
            event_id = r1.json()["event_id"]

            # Replay with identical payload -> 200 + Idempotent-Replay header
            r2 = await client.post(
                "/v1/events",
                json=payload,
                headers={"Idempotency-Key": key},
            )
            assert r2.status_code == 200
            assert r2.headers.get("Idempotent-Replay") == "true"
            assert r2.json()["event_id"] == event_id

            # Same key with different payload -> 409
            diff_payload = dict(payload, amount_minor=99900)
            r3 = await client.post(
                "/v1/events",
                json=diff_payload,
                headers={"Idempotency-Key": key},
            )
            assert r3.status_code == 409

            # Event detail includes transition timeline
            detail = await client.get(f"/v1/events/{event_id}")
            assert detail.status_code == 200
            assert len(detail.json()["transitions"]) >= 1

            # Health & Ready endpoints
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/ready")).status_code == 200
            assert (await client.get("/metrics")).status_code == 200

            # Pagination check
            p1 = await client.get("/v1/events?limit=1")
            assert p1.status_code == 200
            assert len(p1.json()["items"]) == 1
    finally:
        await container.close()


@pytest.mark.integration
async def test_admin_key_protection(pg_engine: AsyncEngine) -> None:
    cfg = _test_settings(admin_key="super-secret-key")
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)
    payload = {
        "event_type": "PAYMENT",
        "payer_account": "aarav.1@okaxis",
        "payee_account": "swiggy@okhdfcbank",
        "amount_minor": 12000,
    }
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r_unauth = await client.post(
                "/v1/events", json=payload, headers={"Idempotency-Key": f"ak-{uuid4().hex}"}
            )
            assert r_unauth.status_code == 401
            r_ok = await client.post(
                "/v1/events",
                json=payload,
                headers={"Idempotency-Key": f"ak-{uuid4().hex}", "X-Admin-Key": "super-secret-key"},
            )
            assert r_ok.status_code == 202
    finally:
        await container.close()


@pytest.mark.integration
async def test_reconciliation_mismatch_types_hash_guard_and_lock(
    pg_engine: AsyncEngine,
) -> None:
    cfg = _test_settings(recon_tolerance_hours=0)
    container = build_container(cfg)
    clock = SystemClock()
    now = clock.now()
    tag = uuid4().hex[:8]
    k_match = f"rec-match-{tag}"
    k_diff = f"rec-diff-{tag}"
    k_miss = f"rec-miss-{tag}"
    k_orphan = f"rec-orphan-{tag}"

    try:
        # Insert 3 posted ledger events directly
        async with container.engine.begin() as conn:
            for k, amt in ((k_match, 10000), (k_diff, 20000), (k_miss, 30000)):
                eid = uuid4()
                await conn.execute(
                    text(
                        """
                        INSERT INTO events (
                            id, idempotency_key, event_type, payer_account, payee_account,
                            amount_minor, status, received_at, processed_at
                        )
                        VALUES (
                            :id, :k, 'PAYMENT', 'p@okaxis', 'm@okhdfcbank',
                            :amt, 'POSTED', :ts, :ts
                        )
                        """
                    ),
                    {"id": eid, "k": k, "amt": amt, "ts": now - timedelta(hours=2)},
                )
                await conn.execute(
                    text(
                        """
                        INSERT INTO ledger_entries (
                            event_id, account, direction, amount_minor, currency, created_at
                        )
                        VALUES (:eid, 'p@okaxis', 'DEBIT', :amt, 'INR', :ts),
                               (:eid, 'm@okhdfcbank', 'CREDIT', :amt, 'INR', :ts)
                        """
                    ),
                    {"eid": eid, "amt": amt, "ts": now - timedelta(hours=2)},
                )

        rows = [
            SettlementRow(external_ref=k_match, amount_minor=10000, settled_at=now),
            SettlementRow(external_ref=k_diff, amount_minor=25000, settled_at=now),
            SettlementRow(external_ref=k_orphan, amount_minor=9999, settled_at=now),
        ]
        csv_bytes = rows_to_csv_bytes(rows)
        src1 = InMemoryCsvSettlementSource(csv_bytes, source_name=f"test-{tag}.csv")
        run, bad = await container.reconcile.execute(src1, as_of=now, tolerance_hours=0)
        assert not bad
        assert run.total_matched >= 1

        async with container.uow() as uow:
            mismatches = await uow.recon.list_mismatches(run_id=UUID(str(run.id)), limit=500)
        found_types = {m.external_ref: m.mismatch_type for m in mismatches}
        assert found_types[k_diff] == MismatchType.AMOUNT_DIFF
        assert found_types[k_miss] == MismatchType.MISSING_IN_SETTLEMENT
        assert found_types[k_orphan] == MismatchType.MISSING_IN_LEDGER

        # Same file twice rejected by hash guard
        src2 = InMemoryCsvSettlementSource(csv_bytes, source_name=f"test-{tag}.csv")
        with pytest.raises(AlreadyReconciledError):
            await container.reconcile.execute(src2, as_of=now, tolerance_hours=0)

        # Advisory lock prevents concurrent runs
        async with (
            container.engine.connect() as conn1,
            advisory_lock(conn1),
            container.engine.connect() as conn2,
        ):
            with pytest.raises(AlreadyRunningError):
                async with advisory_lock(conn2):
                    pass
    finally:
        await container.close()
