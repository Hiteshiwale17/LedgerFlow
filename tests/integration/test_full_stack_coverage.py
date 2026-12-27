"""Full-stack integration tests covering WorkerRunner, Simulator, Stats, ML, Drift, and API."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.adapters.settlement_csv import CsvSettlementSource, rows_to_csv_bytes
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.domain.models import SettlementRow
from ledgerflow.interfaces.api.app import create_app
from ledgerflow.workers.processor_default import DefaultEventProcessor
from ledgerflow.workers.runner import WorkerRunner


def _cfg(tmp_path: Path) -> Settings:
    url = os.environ["TEST_DATABASE_URL"]
    return Settings(
        database_url=url,
        test_database_url=url,
        admin_key="",
        worker_embedded=False,
        worker_concurrency=4,
        queue_maxsize=20,
        claim_batch_size=10,
        reaper_interval_seconds=0.5,
        models_dir=str(tmp_path / "models"),
    )


@pytest.mark.integration
async def test_worker_runner_processes_and_shuts_down_cleanly(
    pg_engine: AsyncEngine, tmp_path: Path
) -> None:
    cfg = _cfg(tmp_path)
    container = build_container(cfg)
    prefix = f"wr-{uuid4().hex[:6]}"
    try:
        for i in range(15):
            await container.ingest.execute(
                IngestRequest(
                    idempotency_key=f"{prefix}-{i}",
                    event_type=EventType.PAYMENT,
                    payer_account="aarav.1@okaxis" if i < 13 else "blocked.user@okaxis",
                    payee_account="swiggy@okhdfcbank",
                    amount_minor=15000 + i * 100,
                )
            )

        runner = WorkerRunner(
            settings=cfg,
            uow_factory=container.uow,
            clock=container.clock,
            processor=DefaultEventProcessor(uow_factory=container.uow),
            snapshot_interval_seconds=0.3,
        )
        task = asyncio.create_task(runner.run(install_signals=False, drain_timeout=5.0))
        await asyncio.sleep(1.5)
        runner.request_shutdown()
        await asyncio.wait_for(task, timeout=10.0)
        assert runner.processed_count >= 1

        async with container.uow() as uow:
            hbs = await uow.stats.list_heartbeats()
            assert any(h.worker_id == runner.worker_id for h in hbs)
    finally:
        await container.close()


@pytest.mark.integration
async def test_all_api_endpoints_end_to_end(pg_engine: AsyncEngine, tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    container = build_container(cfg)
    app = create_app(cfg, container_override=container)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Simulator start -> pause -> resume -> status -> stop
            r_start = await client.post(
                "/v1/simulator/start",
                json={"rate": 20, "duration_seconds": 5, "duplicate_rate": 0.2, "seed": 11},
            )
            assert r_start.status_code == 200
            await asyncio.sleep(0.6)
            assert (await client.post("/v1/simulator/pause")).status_code == 200
            assert (await client.post("/v1/simulator/pause")).status_code == 200
            st = (await client.get("/v1/simulator/status")).json()
            assert st["sent"] >= 1
            assert (await client.post("/v1/simulator/stop")).status_code == 200

            # Settlement generate & reconcile directly
            r_settle = await client.post(
                "/v1/simulator/settlement",
                json={"run_reconciliation": True, "seed": 77},
            )
            assert r_settle.status_code == 200
            run_id = r_settle.json()["run_id"]

            # Also download CSV without reconciling
            r_csv = await client.post(
                "/v1/simulator/settlement",
                json={"run_reconciliation": False, "seed": 78},
            )
            assert r_csv.status_code == 200
            assert "external_ref" in r_csv.text

            # Upload CSV endpoint
            upload_csv = rows_to_csv_bytes(
                [
                    SettlementRow(
                        external_ref=f"up-orphan-{uuid4().hex[:6]}",
                        amount_minor=12345,
                        settled_at=container.clock.now(),
                    )
                ]
            )
            r_up = await client.post(
                "/v1/reconciliation/runs",
                files={"file": (f"up-{uuid4().hex[:6]}.csv", upload_csv, "text/csv")},
            )
            assert r_up.status_code == 200

            # Disk streaming CsvSettlementSource check
            csv_file = tmp_path / "disk.csv"
            csv_file.write_bytes(upload_csv)
            disk_src = CsvSettlementSource(csv_file)
            streamed = [row async for row in disk_src.stream_rows()]
            assert len(streamed) == 1

            # Recon history, detail, mismatches
            assert (await client.get("/v1/reconciliation/runs")).status_code == 200
            assert (await client.get(f"/v1/reconciliation/runs/{run_id}")).status_code == 200
            assert (
                await client.get(f"/v1/reconciliation/runs/{run_id}/mismatches")
            ).status_code == 200

            # ML anomaly score (idempotent second call scores 0) + get
            s1 = await client.post("/v1/anomalies/score", json={"retrain": True})
            assert s1.status_code == 200
            s2 = await client.post("/v1/anomalies/score", json={"retrain": False})
            assert s2.status_code == 200
            assert s2.json()["scored_count"] == 0
            a_get = await client.get("/v1/anomalies")
            assert a_get.status_code == 200
            assert a_get.json()["model_version"] is not None

            # Drift check + history
            d1 = await client.post("/v1/drift/check", json={"window_minutes": 30})
            assert d1.status_code == 200
            assert len(d1.json()["reports"]) == 3
            d_get = await client.get("/v1/drift")
            assert d_get.status_code == 200
            assert len(d_get.json()["latest"]) == 3

            # Stats overview & timeseries (15m/1h/24h)
            assert (await client.get("/v1/stats/overview")).status_code == 200
            for win in ("15m", "1h", "24h"):
                r_ts = await client.get(f"/v1/stats/timeseries?window={win}")
                assert r_ts.status_code == 200

            # DLQ list & replay
            assert (await client.get("/v1/dlq")).status_code == 200
            r_rep = await client.post("/v1/dlq/replay", json={"replay_all": True})
            assert r_rep.status_code == 200

            # System info hides workers older than 10 minutes
            from datetime import timedelta

            from ledgerflow.domain.models import WorkerHeartbeat

            old_time = container.clock.now() - timedelta(minutes=15)
            async with container.uow() as uow:
                await uow.stats.upsert_heartbeat(
                    WorkerHeartbeat(
                        worker_id="stale-worker-15m",
                        started_at=old_time - timedelta(minutes=5),
                        last_seen=old_time,
                        processed_count=7,
                        pid=99999,
                    )
                )
                await uow.commit()
            sys_r = await client.get("/v1/system")
            assert sys_r.status_code == 200
            assert sys_r.json()["migration_version"] == "0009"
            worker_ids = [w["worker_id"] for w in sys_r.json()["workers"]]
            assert "stale-worker-15m" not in worker_ids
    finally:
        await container.close()
