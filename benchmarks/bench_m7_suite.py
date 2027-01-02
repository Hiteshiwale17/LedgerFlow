"""Comprehensive honest M7 benchmark suite (3 runs each, median & range, separate processes).

Measures:
- HTTP ingestion API throughput & p50/p95/p99 latency at concurrency 1, 10, 50
- Worker pool throughput across concurrency {1,2,4,8,16} and batch size {10,20,50}
- Duplicate storm (10,000 requests over 500 keys -> strictly 500 events)
- Crash recovery (expired lease reclaimed by reaper -> zero lost events, balanced ledger)
- Real EXPLAIN output for stats query
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psutil
from sqlalchemy import text

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.application.claim_events import ClaimEvents
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.application.post_to_ledger import PostToLedger
from ledgerflow.application.reap_leases import ReapLeases
from ledgerflow.config import Settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.generator.events import EventGenerator


def _median_range(values: list[float]) -> dict[str, float]:
    return {
        "median": round(float(statistics.median(values)), 2),
        "min": round(float(min(values)), 2),
        "max": round(float(max(values)), 2),
    }


async def _bench_ingest_once(base_url: str, total: int, concurrency: int) -> dict[str, Any]:
    gen = EventGenerator(seed=101, duplicate_rate=0.0, key_prefix=f"ing-{uuid4().hex[:5]}")
    payloads = gen.generate_batch(total)
    latencies: list[float] = []
    errors = 0
    sem = asyncio.Semaphore(concurrency)

    async def one(client: httpx.AsyncClient, idx: int) -> None:
        nonlocal errors
        ev = payloads[idx]
        async with sem:
            t0 = time.perf_counter()
            try:
                r = await client.post(
                    f"{base_url}/v1/events",
                    json={
                        "event_type": ev.event_type,
                        "payer_account": ev.payer_account,
                        "payee_account": ev.payee_account,
                        "amount_minor": ev.amount_minor,
                        "currency": ev.currency,
                        "payload": ev.payload,
                    },
                    headers={"Idempotency-Key": ev.idempotency_key},
                )
                if r.status_code not in (200, 202):
                    errors += 1
            except Exception:
                errors += 1
            latencies.append((time.perf_counter() - t0) * 1000.0)

    t_start = time.perf_counter()
    limits = httpx.Limits(
        max_connections=max(20, concurrency),
        max_keepalive_connections=concurrency,
    )
    async with httpx.AsyncClient(timeout=30.0, limits=limits) as client:
        await asyncio.gather(*(one(client, i) for i in range(total)))
    wall = time.perf_counter() - t_start
    latencies.sort()

    def pct(p: float) -> float:
        return latencies[min(len(latencies) - 1, int(p * len(latencies)))]

    return {
        "eps": total / max(wall, 1e-6),
        "p50": pct(0.50),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "errors": errors,
        "wall": wall,
    }


async def _bench_worker_config(
    db_url: str,
    *,
    count: int,
    concurrency: int,
    batch_size: int,
) -> float:
    cfg = Settings(
        database_url=db_url,
        test_database_url=db_url,
        worker_concurrency=concurrency,
        claim_batch_size=batch_size,
        db_pool_size=max(10, concurrency + 2),
        worker_embedded=False,
    )
    container = build_container(cfg)
    pfx = f"wk-{uuid4().hex[:5]}"
    gen = EventGenerator(seed=202, duplicate_rate=0.0, permanent_failure_rate=0.0, key_prefix=pfx)
    try:
        # Insert directly via ingest use case in bounded parallel batches
        sem = asyncio.Semaphore(16)

        async def ingest_one(i: int) -> None:
            ev = gen.next_event()
            async with sem:
                await container.ingest.execute(
                    IngestRequest(
                        idempotency_key=f"{pfx}-{i}",
                        event_type=EventType(ev.event_type),
                        payer_account=ev.payer_account,
                        payee_account=ev.payee_account,
                        amount_minor=ev.amount_minor,
                        currency=ev.currency,
                        payload=ev.payload,
                    )
                )

        await asyncio.gather(*(ingest_one(i) for i in range(count)))

        claim = ClaimEvents(container.uow, container.clock, batch_size=batch_size, lease_seconds=30)
        post = PostToLedger(container.uow, container.clock)
        wid = f"bench-{concurrency}-{batch_size}-{uuid4().hex[:4]}"
        t0 = time.perf_counter()

        async def consumer() -> None:
            while True:
                batch = await claim.execute(wid, batch_size=batch_size)
                if not batch:
                    return
                for ev in batch:
                    await post.execute(ev, worker_id=wid)

        await asyncio.gather(*(consumer() for _ in range(concurrency)))
        wall = time.perf_counter() - t0
        return count / max(wall, 1e-6)
    finally:
        await container.close()


async def _bench_duplicate_storm(
    db_url: str, *, requests: int = 10000, keys: int = 500
) -> dict[str, Any]:
    cfg = Settings(database_url=db_url, test_database_url=db_url, db_pool_size=20)
    container = build_container(cfg)
    pfx = f"storm-{uuid4().hex[:5]}"
    try:
        sem = asyncio.Semaphore(32)
        t0 = time.perf_counter()

        async def fire(i: int) -> None:
            k = f"{pfx}-{i % keys}"
            async with sem:
                await container.ingest.execute(
                    IngestRequest(
                        idempotency_key=k,
                        event_type=EventType.PAYMENT,
                        payer_account="alice@okaxis",
                        payee_account="swiggy@okhdfcbank",
                        amount_minor=1000 + (i % keys),
                    )
                )

        await asyncio.gather(*(fire(i) for i in range(requests)))
        wall = time.perf_counter() - t0
        async with container.engine.connect() as conn:
            created = int(
                (
                    await conn.execute(
                        text("SELECT COUNT(*) FROM events WHERE idempotency_key LIKE :p"),
                        {"p": f"{pfx}-%"},
                    )
                ).scalar_one()
            )
        return {
            "requests": requests,
            "unique_keys": keys,
            "events_created": created,
            "wall_seconds": round(wall, 3),
            "req_per_sec": round(requests / max(wall, 1e-6), 2),
        }
    finally:
        await container.close()


async def _bench_recovery(db_url: str, *, count: int = 40) -> dict[str, Any]:
    clock = FakeClock()
    cfg = Settings(database_url=db_url, test_database_url=db_url, lease_seconds=5)
    container = build_container(cfg, clock=clock)
    pfx = f"recov-{uuid4().hex[:5]}"
    try:
        for i in range(count):
            await container.ingest.execute(
                IngestRequest(
                    idempotency_key=f"{pfx}-{i}",
                    event_type=EventType.PAYMENT,
                    payer_account="alice@okaxis",
                    payee_account="swiggy@okhdfcbank",
                    amount_minor=2000 + i,
                )
            )
        claim = ClaimEvents(container.uow, clock, batch_size=count, lease_seconds=5)
        post = PostToLedger(container.uow, clock)
        reap = ReapLeases(container.uow, clock)

        # Simulate worker claiming all events and crashing before posting
        claimed = await claim.execute("crashed-worker", batch_size=count)
        assert len(claimed) == count

        # Advance past lease expiry and measure recovery time until all posted
        t0 = time.perf_counter()
        clock.advance(seconds=10)
        reaped = await reap.execute()
        recovered_batch = await claim.execute("healthy-worker", batch_size=count)
        for ev in recovered_batch:
            await post.execute(ev, worker_id="healthy-worker")
        recovery_ms = (time.perf_counter() - t0) * 1000.0

        async with container.engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT
                            COUNT(*) FILTER (WHERE status='POSTED') AS posted,
                            COALESCE((
                                SELECT SUM(le.amount_minor) FILTER (WHERE le.direction='DEBIT')
                                FROM ledger_entries le JOIN events e2 ON e2.id = le.event_id
                                WHERE e2.idempotency_key LIKE :p
                            ), 0) AS dr,
                            COALESCE((
                                SELECT SUM(le.amount_minor) FILTER (WHERE le.direction='CREDIT')
                                FROM ledger_entries le JOIN events e2 ON e2.id = le.event_id
                                WHERE e2.idempotency_key LIKE :p
                            ), 0) AS cr
                        FROM events WHERE idempotency_key LIKE :p
                        """
                    ),
                    {"p": f"{pfx}-%"},
                )
            ).one()
        return {
            "count": count,
            "reaped": reaped,
            "posted_after_recovery": int(row.posted),
            "ledger_balanced": int(row.dr) == int(row.cr),
            "recovery_ms": round(recovery_ms, 2),
        }
    finally:
        await container.close()


async def _capture_explain(db_url: str) -> str:
    cfg = Settings(database_url=db_url, test_database_url=db_url)
    container = build_container(cfg)
    try:
        async with container.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        EXPLAIN ANALYZE
                        SELECT id, received_at
                        FROM events
                        WHERE status = 'RECEIVED' AND next_attempt_at <= :now
                        ORDER BY next_attempt_at ASC
                        LIMIT 20
                        """
                    ),
                    {"now": datetime.now(UTC) + timedelta(minutes=1)},
                )
            ).all()
        return "\n".join(str(r[0]) for r in rows)
    finally:
        await container.close()


async def main() -> None:
    db_url = os.environ["DATABASE_URL"]
    cfg = Settings(database_url=db_url, test_database_url=db_url)
    container = build_container(cfg)
    async with container.engine.connect() as conn:
        pg_version = str((await conn.execute(text("SELECT version()"))).scalar_one())
    await container.close()

    # Start separate API process (WORKER_EMBEDDED=false)
    env = dict(os.environ, WORKER_EMBEDDED="false", LOG_LEVEL="WARNING")
    api_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "ledgerflow.interfaces.api.app:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        "8091",
    ]
    api_proc = await asyncio.to_thread(
        subprocess.Popen,
        api_cmd,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = "http://127.0.0.1:8091"
        async with httpx.AsyncClient() as c:
            for _ in range(40):
                try:
                    if (await c.get(f"{base_url}/health", timeout=1.0)).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.5)

        ingest_results: dict[str, Any] = {}
        for conc, total in ((1, 100), (10, 300), (50, 400)):
            runs = [await _bench_ingest_once(base_url, total, conc) for _ in range(3)]
            ingest_results[f"c{conc}"] = {
                "concurrency": conc,
                "requests_per_run": total,
                "eps": _median_range([r["eps"] for r in runs]),
                "p50_ms": _median_range([r["p50"] for r in runs]),
                "p95_ms": _median_range([r["p95"] for r in runs]),
                "p99_ms": _median_range([r["p99"] for r in runs]),
                "total_errors": sum(int(r["errors"]) for r in runs),
            }
    finally:
        api_proc.terminate()
        api_proc.wait(timeout=10)

    worker_conc_results: dict[str, Any] = {}
    for conc in (1, 2, 4, 8, 16):
        eps_runs = [
            await _bench_worker_config(db_url, count=300, concurrency=conc, batch_size=20)
            for _ in range(3)
        ]
        worker_conc_results[f"c{conc}"] = {
            "concurrency": conc,
            "batch_size": 20,
            "events_per_run": 300,
            "eps": _median_range(eps_runs),
        }

    worker_batch_results: dict[str, Any] = {}
    for bs in (10, 20, 50):
        eps_runs = [
            await _bench_worker_config(db_url, count=300, concurrency=8, batch_size=bs)
            for _ in range(3)
        ]
        worker_batch_results[f"b{bs}"] = {
            "concurrency": 8,
            "batch_size": bs,
            "events_per_run": 300,
            "eps": _median_range(eps_runs),
        }

    dup_storm = await _bench_duplicate_storm(db_url, requests=10000, keys=500)
    recovery = await _bench_recovery(db_url, count=40)
    explain_plan = await _capture_explain(db_url)

    payload = {
        "date": datetime.now(UTC).isoformat(),
        "machine": {
            "os": platform.platform(),
            "cpu": platform.processor(),
            "cpu_count": psutil.cpu_count(logical=True),
            "ram_gb": round(psutil.virtual_memory().total / (1024**3), 2),
            "python": platform.python_version(),
        },
        "postgres_version": pg_version,
        "ingest_api": ingest_results,
        "worker_concurrency_sweep": worker_conc_results,
        "worker_batch_sweep": worker_batch_results,
        "duplicate_storm": dup_storm,
        "crash_recovery": recovery,
        "explain_claim_query": explain_plan,
    }
    out_dir = Path("benchmarks/results")
    machine = payload["machine"]
    md_lines = [
        "# LedgerFlow M7 Benchmark Results",
        "",
        f"- **Date:** {payload['date']}",
        (
            f"- **OS / CPU / RAM:** {machine['os']} | "
            f"{machine['cpu_count']} logical CPUs | {machine['ram_gb']} GB RAM"
        ),
        f"- **Python:** {machine['python']}",
        f"- **PostgreSQL:** {pg_version}",
        (
            "- **Runs:** 3 per configuration (median, min–max range). "
            "Separate API process (`WORKER_EMBEDDED=false`)."
        ),
        "",
        "## Ingestion API (`POST /v1/events`)",
        (
            "| Concurrency | Req/run | Events/s (median, min–max) "
            "| p50 ms | p95 ms | p99 ms | Errors |"
        ),
        "|---:|---:|---|---:|---:|---:|---:|",
    ]
    for k in ("c1", "c10", "c50"):
        r = ingest_results[k]
        eps_s = f"{r['eps']['median']} ({r['eps']['min']}–{r['eps']['max']})"
        md_lines.append(
            f"| {r['concurrency']} | {r['requests_per_run']} | {eps_s} "
            f"| {r['p50_ms']['median']} | {r['p95_ms']['median']} "
            f"| {r['p99_ms']['median']} | {r['total_errors']} |"
        )
    md_lines += [
        "",
        "## Worker Concurrency Sweep (`batch_size=20`, 300 events/run)",
        "| Concurrency | Events/s (median, min–max) |",
        "|---:|---|",
    ]
    for k in ("c1", "c2", "c4", "c8", "c16"):
        r = worker_conc_results[k]
        eps_s = f"{r['eps']['median']} ({r['eps']['min']}–{r['eps']['max']})"
        md_lines.append(f"| {r['concurrency']} | {eps_s} |")
    md_lines += [
        "",
        "## Worker Batch Size Sweep (`concurrency=8`, 300 events/run)",
        "| Batch Size | Events/s (median, min–max) |",
        "|---:|---|",
    ]
    for k in ("b10", "b20", "b50"):
        r = worker_batch_results[k]
        eps_s = f"{r['eps']['median']} ({r['eps']['min']}–{r['eps']['max']})"
        md_lines.append(f"| {r['batch_size']} | {eps_s} |")
    storm_line = (
        f"- **Duplicate storm:** `{dup_storm['requests']}` requests over "
        f"`{dup_storm['unique_keys']}` keys → **`{dup_storm['events_created']}` events created** "
        f"in `{dup_storm['wall_seconds']} s` (`{dup_storm['req_per_sec']}` req/s)."
    )
    recovery_line = (
        f"- **Crash recovery:** `{recovery['reaped']}` expired leases reaped → "
        f"**`{recovery['posted_after_recovery']}/{recovery['count']}` posted**, "
        f"ledger balanced: **`{recovery['ledger_balanced']}`**, "
        f"recovery time: **`{recovery['recovery_ms']} ms`**."
    )
    md_lines += [
        "",
        "## Duplicate Storm & Crash Recovery",
        storm_line,
        recovery_line,
        "",
        "## Query Plan (`EXPLAIN ANALYZE` on Claim Query)",
        "```text",
        explain_plan,
        "```",
    ]
    md_text = "\n".join(md_lines) + "\n"
    json_text = json.dumps(payload, indent=2)

    def _write_outputs() -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "m7_suite.json").write_text(json_text, encoding="utf-8")
        (out_dir / "m7_suite.md").write_text(md_text, encoding="utf-8")

    await asyncio.to_thread(_write_outputs)
    print("\n".join(md_lines))


if __name__ == "__main__":
    asyncio.run(main())
