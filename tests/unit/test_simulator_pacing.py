"""Unit tests for Simulator deadline-based pacing and bounded concurrency."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from tests.conftest import FakeUnitOfWork

from ledgerflow.adapters.clock import SystemClock
from ledgerflow.application.ingest_event import CreatedOutcome, IngestRequest
from ledgerflow.application.simulator import SimulatorConfig, TrafficSimulator


class SlowFakeIngest:
    """Simulates ~40ms DB round-trip per insert (sequential would cap at ~20/s)."""

    async def execute(self, req: IngestRequest) -> CreatedOutcome:
        await asyncio.sleep(0.04)
        return CreatedOutcome(event_id=uuid4(), response={"event_id": str(uuid4())})


async def test_simulator_actual_rate_within_10_percent_of_target() -> None:
    store: dict[str, object] = {"events": {}, "idem": {}, "transitions": []}
    sim = TrafficSimulator(
        SlowFakeIngest(),  # type: ignore[arg-type]
        lambda: FakeUnitOfWork(store),
        SystemClock(),
        max_rate=200,
        max_seconds=30,
        max_in_flight=32,
    )
    target = 25
    duration = 3
    await sim.start(
        SimulatorConfig(
            rate=target,
            duration_seconds=duration,
            duplicate_rate=0.0,
            bad_data_rate=0.0,
            seed=7,
        )
    )
    await asyncio.sleep(duration + 0.6)
    st = sim.status()
    assert st["running"] is False
    assert st["target_rate"] == target
    actual = st["actual_rate"]
    # Must be within ±10% of target rate even with 40ms ingest latency
    assert target * 0.9 <= actual <= target * 1.1, (
        f"target={target}, actual={actual}, sent={st['sent']}"
    )
