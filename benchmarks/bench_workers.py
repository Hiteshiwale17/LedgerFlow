"""Benchmark: end-to-end worker throughput across concurrency levels."""

from __future__ import annotations

import asyncio
import json
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.config import get_settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.generator.events import EventGenerator
from ledgerflow.workers.runner import WorkerRunner


async def run_worker_bench(*, count: int = 1000, concurrency: int = 8) -> dict[str, object]:
    cfg = get_settings()
    cfg.worker_concurrency = concurrency
    container = build_container(cfg)
    gen = EventGenerator(
        seed=202,
        duplicate_rate=0.0,
        permanent_failure_rate=0.0,
        key_prefix=f"wb-{uuid4().hex[:4]}",
    )

    try:
        for _ in range(count):
            ev = gen.next_event()
            await container.ingest.execute(
                IngestRequest(
                    idempotency_key=ev.idempotency_key,
                    event_type=EventType(ev.event_type),
                    payer_account=ev.payer_account,
                    payee_account=ev.payee_account,
                    amount_minor=ev.amount_minor,
                    currency=ev.currency,
                    payload=ev.payload,
                )
            )

        runner = WorkerRunner(
            settings=cfg,
            uow_factory=container.uow,
            clock=container.clock,
            worker_id=f"bench-w-{concurrency}",
        )
        t0 = time.perf_counter()
        while True:
            batch = await runner.claim_uc.execute(runner.worker_id, batch_size=cfg.claim_batch_size)
            if not batch:
                break
            await asyncio.gather(*(runner.pool.process_one(ev) for ev in batch))
        wall_s = time.perf_counter() - t0

        result = {
            "benchmark": "workers",
            "ts": datetime.now(UTC).isoformat(),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "count": count,
            "worker_concurrency": concurrency,
            "claim_batch_size": cfg.claim_batch_size,
            "wall_seconds": round(wall_s, 3),
            "events_per_sec": round(count / max(wall_s, 1e-6), 2),
        }
        return result
    finally:
        await container.close()


def save_result(result: dict[str, object]) -> None:
    out_dir = Path("benchmarks/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "workers_latest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    res = asyncio.run(run_worker_bench())
    save_result(res)
    print(json.dumps(res, indent=2))
