"""Reconciliation orchestration use case with hash guard and advisory lock."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncEngine

from ledgerflow.adapters.postgres.locks import advisory_lock
from ledgerflow.domain.enums import ReconStatus
from ledgerflow.domain.errors import AlreadyReconciledError
from ledgerflow.domain.models import ReconciliationRun, SettlementRow
from ledgerflow.observability.context import run_id_var
from ledgerflow.observability.logging import get_logger
from ledgerflow.observability.metrics import MISMATCHES_TOTAL
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.settlement_source import BadSettlementRow, SettlementSource
from ledgerflow.ports.unit_of_work import UnitOfWork

logger = get_logger(__name__)

SETTLEMENT_CHUNK_SIZE = 5000


class RunReconciliation:
    """Streams a settlement CSV into Postgres and reconciles against the ledger."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        engine: AsyncEngine,
        clock: Clock,
        *,
        tolerance_hours: int = 24,
    ) -> None:
        self._uow_factory = uow_factory
        self._engine = engine
        self._clock = clock
        self._tolerance_hours = tolerance_hours

    async def execute(
        self,
        source: SettlementSource,
        *,
        as_of: datetime | None = None,
        tolerance_hours: int | None = None,
    ) -> tuple[ReconciliationRun, list[BadSettlementRow]]:
        now = self._clock.now()
        effective_as_of = as_of or now
        effective_tol = self._tolerance_hours if tolerance_hours is None else tolerance_hours

        # 1. File hash guard prevents duplicate reconciliation of the exact same file.
        async with self._uow_factory() as uow:
            existing = await uow.recon.find_by_source_hash(source.source_name, source.file_sha256)
            if existing is not None:
                raise AlreadyReconciledError(source.source_name, source.file_sha256)

        run_id: UUID = uuid4()
        token = run_id_var.set(str(run_id))
        try:
            # 2. PostgreSQL advisory lock guarantees only one active run at a time.
            async with self._engine.connect() as lock_conn, advisory_lock(lock_conn):
                async with self._uow_factory() as uow:
                    await uow.recon.create_run(
                        run_id=run_id,
                        source_name=source.source_name,
                        file_sha256=source.file_sha256,
                        as_of=effective_as_of,
                        started_at=now,
                    )
                    await uow.commit()

                try:
                    chunk: list[SettlementRow] = []
                    inserted_rows = 0
                    async for row in source.stream_rows():
                        chunk.append(row)
                        if len(chunk) >= SETTLEMENT_CHUNK_SIZE:
                            async with self._uow_factory() as uow:
                                inserted_rows += await uow.recon.insert_settlement_chunk(
                                    run_id=run_id, rows=chunk
                                )
                                await uow.commit()
                            chunk.clear()

                    if chunk:
                        async with self._uow_factory() as uow:
                            inserted_rows += await uow.recon.insert_settlement_chunk(
                                run_id=run_id, rows=chunk
                            )
                            await uow.commit()

                    async with self._uow_factory() as uow:
                        matched, mismatched = await uow.recon.compute_matches_and_mismatches(
                            run_id=run_id,
                            as_of=effective_as_of,
                            tolerance_hours=effective_tol,
                            now=self._clock.now(),
                        )
                        counts_by_type = await uow.recon.mismatch_counts_by_type(run_id)
                        await uow.recon.finish_run(
                            run_id=run_id,
                            status=ReconStatus.COMPLETED,
                            total_matched=matched,
                            total_mismatch=mismatched,
                            finished_at=self._clock.now(),
                        )
                        completed = await uow.recon.get_run(run_id)
                        await uow.commit()

                    for mtype, cnt in counts_by_type.items():
                        MISMATCHES_TOTAL.labels(mismatch_type=mtype).inc(cnt)

                    logger.info(
                        "reconciliation_completed",
                        source=source.source_name,
                        rows=inserted_rows,
                        matched=matched,
                        mismatch=mismatched,
                        bad_rows=len(source.bad_rows),
                    )
                    assert completed is not None
                    return completed, source.bad_rows

                except Exception:
                    # Mark run FAILED in its own transaction before releasing lock.
                    async with self._uow_factory() as uow:
                        await uow.recon.finish_run(
                            run_id=run_id,
                            status=ReconStatus.FAILED,
                            total_matched=0,
                            total_mismatch=0,
                            finished_at=self._clock.now(),
                        )
                        await uow.commit()
                    raise
        finally:
            run_id_var.reset(token)


async def get_run_detail(
    uow_factory: Callable[[], UnitOfWork],
    run_id: UUID,
) -> dict[str, Any] | None:
    async with uow_factory() as uow:
        run = await uow.recon.get_run(run_id)
        if run is None:
            return None
        by_type = await uow.recon.mismatch_counts_by_type(run_id)
    return {
        "id": str(run.id),
        "source_name": run.source_name,
        "file_sha256": run.file_sha256,
        "as_of": run.as_of.isoformat(),
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "status": run.status.value,
        "total_matched": run.total_matched,
        "total_mismatch": run.total_mismatch,
        "by_type": by_type,
    }
