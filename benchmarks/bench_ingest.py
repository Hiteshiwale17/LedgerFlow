"""Benchmark: measure POST /v1/events throughput and latency distribution."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from ledgerflow.generator.events import EventGenerator


async def run_ingest_bench(
    *,
    base_url: str = "http://localhost:8000",
    total_requests: int = 1000,
    concurrency: int = 20,
) -> dict[str, object]:
    gen = EventGenerator(seed=101, duplicate_rate=0.05, key_prefix="bench")
    payloads = gen.generate_batch(total_requests)
    latencies_ms: list[float] = []
    status_counts: dict[int, int] = {}
    sem = asyncio.Semaphore(concurrency)

    async def send_one(client: httpx.AsyncClient, idx: int) -> None:
        ev = payloads[idx]
        async with sem:
            t0 = time.perf_counter()
            resp = await client.post(
                f"{base_url}/v1/events",
                json={
                    "event_type": ev.event_type,
                    "payer_account": ev.payer_account,
                    "payee_account": ev.payee_account,
                    "amount_minor": ev.amount_minor,
                    "currency": ev.currency,
                    "payload": ev.payload,
                },
                headers={"Idempotency-Key": f"{ev.idempotency_key}-{uuid4().hex[:4]}"},
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed)
            status_counts[resp.status_code] = status_counts.get(resp.status_code, 0) + 1

    start = time.perf_counter()
    async with httpx.AsyncClient(timeout=30.0) as client:
        await asyncio.gather(*(send_one(client, i) for i in range(total_requests)))
    wall_s = time.perf_counter() - start
    latencies_ms.sort()

    def pct(p: float) -> float:
        idx = min(len(latencies_ms) - 1, int(p * len(latencies_ms)))
        return round(latencies_ms[idx], 2)

    result = {
        "benchmark": "ingest",
        "ts": datetime.now(UTC).isoformat(),
        "total_requests": total_requests,
        "concurrency": concurrency,
        "wall_seconds": round(wall_s, 3),
        "events_per_sec": round(total_requests / max(wall_s, 1e-6), 2),
        "p50_ms": pct(0.50),
        "p95_ms": pct(0.95),
        "p99_ms": pct(0.99),
        "mean_ms": round(statistics.mean(latencies_ms), 2),
        "status_counts": status_counts,
    }
    return result


def save_result(result: dict[str, object]) -> None:
    out_dir = Path("benchmarks/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ingest_latest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    res = asyncio.run(run_ingest_bench())
    save_result(res)
    print(json.dumps(res, indent=2))
