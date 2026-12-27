"""Composition root wiring adapters into application use cases."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ledgerflow.adapters.clock import SystemClock
from ledgerflow.adapters.postgres.engine import create_engine, create_session_factory
from ledgerflow.adapters.postgres.uow import SqlAlchemyUnitOfWork
from ledgerflow.application.check_drift import CheckDrift
from ledgerflow.application.ingest_event import IngestEvent
from ledgerflow.application.reconcile import RunReconciliation
from ledgerflow.application.replay_dlq import ReplayDLQ
from ledgerflow.application.score_anomalies import ScoreAnomalies
from ledgerflow.application.simulator import TrafficSimulator
from ledgerflow.application.stats import GetStats
from ledgerflow.config import Settings
from ledgerflow.ports.clock import Clock


@dataclass
class Container:
    """Holds shared infrastructure handles and application use cases."""

    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    clock: Clock
    ingest: IngestEvent
    replay_dlq: ReplayDLQ
    reconcile: RunReconciliation
    stats: GetStats
    score_anomalies: ScoreAnomalies
    check_drift: CheckDrift
    simulator: TrafficSimulator

    def uow(self) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(self.session_factory)

    async def close(self) -> None:
        await self.simulator.stop()
        await self.engine.dispose()


def build_container(settings: Settings, *, clock: Clock | None = None) -> Container:
    """Construct the application dependency container."""
    eng = create_engine(settings.database_url, pool_size=settings.db_pool_size)
    sf = create_session_factory(eng)
    clk: Clock = clock or SystemClock()

    def uow_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sf)

    ingest = IngestEvent(
        uow_factory,
        clk,
        high_watermark=settings.ingest_high_watermark,
        idempotency_ttl_hours=settings.idempotency_ttl_hours,
    )
    replay_dlq = ReplayDLQ(uow_factory, clk)
    reconcile = RunReconciliation(
        uow_factory,
        eng,
        clk,
        tolerance_hours=settings.recon_tolerance_hours,
    )
    stats = GetStats(uow_factory, clk)
    contamination: str | float = (
        "auto"
        if settings.anomaly_contamination == "auto"
        else float(settings.anomaly_contamination)
    )
    score_anomalies = ScoreAnomalies(
        uow_factory,
        clk,
        models_dir=settings.models_dir,
        contamination=contamination,
    )
    check_drift = CheckDrift(uow_factory, clk)
    simulator = TrafficSimulator(
        ingest,
        uow_factory,
        clk,
        max_rate=settings.simulator_max_rate,
        max_seconds=settings.simulator_max_seconds,
    )

    return Container(
        settings=settings,
        engine=eng,
        session_factory=sf,
        clock=clk,
        ingest=ingest,
        replay_dlq=replay_dlq,
        reconcile=reconcile,
        stats=stats,
        score_anomalies=score_anomalies,
        check_drift=check_drift,
        simulator=simulator,
    )
