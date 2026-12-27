"""Controlled in-process payment traffic simulator driving the real IngestEvent use case.

Uses deadline-based pacing with bounded concurrency (asyncio.Semaphore) so slow DB
round-trips never bottleneck the target events/sec rate.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from ledgerflow.application.ingest_event import (
    CreatedOutcome,
    IngestEvent,
    IngestRequest,
    ReplayOutcome,
)
from ledgerflow.domain.enums import EventType
from ledgerflow.domain.errors import ConflictError, OverloadError
from ledgerflow.generator.events import EventGenerator
from ledgerflow.generator.scenarios import SCENARIOS
from ledgerflow.observability.logging import get_logger
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork

logger = get_logger(__name__)

CHAOS_SETTING_KEY = "chaos_rates"


@dataclass
class SimulatorConfig:
    rate: int = 25
    duration_seconds: int = 60
    duplicate_rate: float = 0.05
    bad_data_rate: float = 0.01
    retryable_failure_rate: float = 0.03
    permanent_failure_rate: float = 0.01
    burst_mode: bool = False
    anomaly_rate: float = 0.03
    drift_shift: bool = False
    seed: int = 42
    scenario: str | None = None


@dataclass
class SimulatorState:
    running: bool = False
    paused: bool = False
    sent: int = 0
    created: int = 0
    duplicates_sent: int = 0
    duplicates_blocked: int = 0
    rejected: int = 0
    shed: int = 0
    elapsed_seconds: float = 0.0
    config: SimulatorConfig = field(default_factory=SimulatorConfig)


class TrafficSimulator:
    """Deadline-paced async traffic simulator with bounded concurrent dispatch."""

    def __init__(
        self,
        ingest: IngestEvent,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        *,
        max_rate: int = 200,
        max_seconds: int = 300,
        max_in_flight: int = 64,
    ) -> None:
        self._ingest = ingest
        self._uow_factory = uow_factory
        self._clock = clock
        self._max_rate = max_rate
        self._max_seconds = max_seconds
        self._max_in_flight = max(1, max_in_flight)
        self._state = SimulatorState()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self._started_monotonic = 0.0
        self._paused_at_monotonic: float | None = None
        self._accumulated_paused_seconds = 0.0

    def _current_elapsed(self) -> float:
        if not self._state.running or self._started_monotonic <= 0:
            return round(self._state.elapsed_seconds, 2)
        now_mono = (
            self._paused_at_monotonic if self._paused_at_monotonic is not None else time.monotonic()
        )
        elapsed = now_mono - self._started_monotonic - self._accumulated_paused_seconds
        return round(max(0.0, elapsed), 2)

    def status(self) -> dict[str, Any]:
        cfg = self._state.config
        elapsed = self._current_elapsed()
        actual_rate = round(self._state.sent / elapsed, 2) if elapsed > 0 else 0.0
        return {
            "running": self._state.running,
            "paused": self._state.paused,
            "sent": self._state.sent,
            "created": self._state.created,
            "duplicates_sent": self._state.duplicates_sent,
            "duplicates_blocked": self._state.duplicates_blocked,
            "rejected": self._state.rejected,
            "shed": self._state.shed,
            "elapsed_seconds": elapsed,
            "target_rate": cfg.rate,
            "actual_rate": actual_rate,
            "max_rate": self._max_rate,
            "max_seconds": self._max_seconds,
            "config": {
                "rate": cfg.rate,
                "duration_seconds": cfg.duration_seconds,
                "duplicate_rate": cfg.duplicate_rate,
                "bad_data_rate": cfg.bad_data_rate,
                "retryable_failure_rate": cfg.retryable_failure_rate,
                "permanent_failure_rate": cfg.permanent_failure_rate,
                "burst_mode": cfg.burst_mode,
                "anomaly_rate": cfg.anomaly_rate,
                "drift_shift": cfg.drift_shift,
                "seed": cfg.seed,
                "scenario": cfg.scenario,
            },
            "scenarios": [
                {
                    "name": s.name,
                    "title": s.title,
                    "description": s.description,
                    "rate": s.rate,
                    "duration_seconds": s.duration_seconds,
                    "duplicate_rate": s.duplicate_rate,
                    "bad_data_rate": s.bad_data_rate,
                    "retryable_failure_rate": s.retryable_failure_rate,
                    "permanent_failure_rate": s.permanent_failure_rate,
                    "burst_mode": s.burst_mode,
                    "anomaly_rate": s.anomaly_rate,
                    "drift_shift": s.drift_shift,
                }
                for s in SCENARIOS.values()
            ],
        }

    async def _persist_chaos(self, cfg: SimulatorConfig) -> None:
        async with self._uow_factory() as uow:
            await uow.stats.set_setting(
                CHAOS_SETTING_KEY,
                {
                    "retryable_failure_rate": cfg.retryable_failure_rate,
                    "permanent_failure_rate": cfg.permanent_failure_rate,
                },
                now=self._clock.now(),
            )
            await uow.commit()

    async def start(self, config: SimulatorConfig) -> dict[str, Any]:
        if self._task is not None and not self._task.done():
            await self.stop()

        clamped = SimulatorConfig(
            rate=max(1, min(config.rate, self._max_rate)),
            duration_seconds=max(1, min(config.duration_seconds, self._max_seconds)),
            duplicate_rate=max(0.0, min(config.duplicate_rate, 0.9)),
            bad_data_rate=max(0.0, min(config.bad_data_rate, 0.5)),
            retryable_failure_rate=max(0.0, min(config.retryable_failure_rate, 0.9)),
            permanent_failure_rate=max(0.0, min(config.permanent_failure_rate, 0.5)),
            burst_mode=config.burst_mode,
            anomaly_rate=max(0.0, min(config.anomaly_rate, 0.8)),
            drift_shift=config.drift_shift,
            seed=config.seed,
            scenario=config.scenario,
        )

        self._stop_event.clear()
        self._pause_event.set()
        self._state = SimulatorState(running=True, paused=False, config=clamped)
        self._started_monotonic = time.monotonic()
        self._paused_at_monotonic = None
        self._accumulated_paused_seconds = 0.0

        try:
            await self._persist_chaos(clamped)
        except Exception as exc:
            logger.warning("simulator_chaos_persist_failed", error=str(exc))

        self._task = asyncio.create_task(self._run_loop(clamped), name="ledgerflow-simulator")
        return self.status()

    async def pause(self) -> dict[str, Any]:
        if not self._state.running:
            return self.status()
        if self._state.paused:
            if self._paused_at_monotonic is not None:
                self._accumulated_paused_seconds += time.monotonic() - self._paused_at_monotonic
                self._paused_at_monotonic = None
            self._state.paused = False
            self._pause_event.set()
        else:
            self._paused_at_monotonic = time.monotonic()
            self._state.elapsed_seconds = self._current_elapsed()
            self._state.paused = True
            self._pause_event.clear()
        return self.status()

    async def stop(self) -> dict[str, Any]:
        self._stop_event.set()
        self._pause_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._started_monotonic > 0 and self._state.running:
            self._state.elapsed_seconds = self._current_elapsed()
        self._paused_at_monotonic = None
        self._accumulated_paused_seconds = 0.0
        self._state.running = False
        self._state.paused = False
        try:
            async with self._uow_factory() as uow:
                await uow.stats.set_setting(
                    CHAOS_SETTING_KEY,
                    {"retryable_failure_rate": 0.0, "permanent_failure_rate": 0.0},
                    now=self._clock.now(),
                )
                await uow.commit()
        except Exception:
            pass
        return self.status()

    async def _send_one(
        self,
        sem: asyncio.Semaphore,
        gen_ev: Any,
    ) -> None:
        async with sem:
            try:
                outcome = await self._ingest.execute(
                    IngestRequest(
                        idempotency_key=gen_ev.idempotency_key,
                        event_type=EventType(gen_ev.event_type),
                        payer_account=gen_ev.payer_account,
                        payee_account=gen_ev.payee_account,
                        amount_minor=gen_ev.amount_minor,
                        currency=gen_ev.currency,
                        payload=gen_ev.payload,
                    )
                )
                if isinstance(outcome, CreatedOutcome):
                    self._state.created += 1
                elif isinstance(outcome, ReplayOutcome):
                    self._state.duplicates_blocked += 1
            except OverloadError:
                self._state.shed += 1
            except (ValueError, ConflictError):
                self._state.rejected += 1
            except Exception as exc:
                self._state.rejected += 1
                logger.warning("simulator_ingest_error", error=str(exc))

    async def _run_loop(self, cfg: SimulatorConfig) -> None:
        prefix = f"sim-{uuid4().hex[:6]}"
        gen = EventGenerator(
            seed=cfg.seed,
            duplicate_rate=cfg.duplicate_rate,
            bad_data_rate=cfg.bad_data_rate,
            permanent_failure_rate=cfg.permanent_failure_rate,
            anomaly_rate=cfg.anomaly_rate,
            drift_shift=cfg.drift_shift,
            key_prefix=prefix,
        )
        sem = asyncio.Semaphore(self._max_in_flight)
        in_flight: set[asyncio.Task[None]] = set()
        interval = 1.0 / cfg.rate
        next_deadline = time.monotonic()

        def _spawn(ev: Any) -> None:
            t = asyncio.create_task(self._send_one(sem, ev))
            in_flight.add(t)
            t.add_done_callback(in_flight.discard)

        try:
            while not self._stop_event.is_set() and self._current_elapsed() < cfg.duration_seconds:
                await self._pause_event.wait()
                if self._stop_event.is_set():
                    break

                now_mono = time.monotonic()
                if now_mono < next_deadline:
                    try:
                        await asyncio.wait_for(
                            self._stop_event.wait(),
                            timeout=next_deadline - now_mono,
                        )
                        break
                    except TimeoutError:
                        pass

                elapsed_active = self._current_elapsed()
                burst_factor = 3 if (cfg.burst_mode and int(elapsed_active) % 6 < 2) else 1
                # Advance deadline strictly against the original cadence to avoid drift
                next_deadline += interval * burst_factor

                for _ in range(burst_factor):
                    if self._stop_event.is_set():
                        break
                    ev = gen.next_event()
                    self._state.sent += 1
                    if ev.is_duplicate:
                        self._state.duplicates_sent += 1
                    _spawn(ev)

                # Guard against unbounded task accumulation if downstream stalls badly
                if len(in_flight) >= self._max_in_flight * 2:
                    _, pending = await asyncio.wait(in_flight, return_when=asyncio.FIRST_COMPLETED)
                    in_flight.intersection_update(pending)

            if in_flight:
                await asyncio.gather(*in_flight, return_exceptions=True)
        except asyncio.CancelledError:
            for t in list(in_flight):
                t.cancel()
            await asyncio.gather(*in_flight, return_exceptions=True)
            raise
        finally:
            self._state.elapsed_seconds = self._current_elapsed()
            self._paused_at_monotonic = None
            self._state.running = False
            self._state.paused = False
