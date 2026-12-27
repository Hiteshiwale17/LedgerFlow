"""PostgreSQL ReconRepo adapter: chunked settlement inserts & SQL FULL OUTER JOIN matching."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from ledgerflow.adapters.postgres.tables import (
    reconciliation_mismatches_table,
    reconciliation_runs_table,
    settlement_records_table,
)
from ledgerflow.domain.enums import MismatchType, ReconStatus
from ledgerflow.domain.models import Mismatch, ReconciliationRun, SettlementRow


def _row_to_run(row: Any) -> ReconciliationRun:
    return ReconciliationRun(
        id=row.id,
        source_name=row.source_name,
        file_sha256=row.file_sha256,
        as_of=row.as_of,
        started_at=row.started_at,
        finished_at=row.finished_at,
        status=ReconStatus(row.status),
        total_matched=int(row.total_matched),
        total_mismatch=int(row.total_mismatch),
    )


class PostgresReconRepo:
    """Async PostgreSQL implementation of ReconRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_source_hash(
        self,
        source_name: str,
        file_sha256: str,
    ) -> ReconciliationRun | None:
        row = (
            await self._session.execute(
                select(reconciliation_runs_table).where(
                    reconciliation_runs_table.c.source_name == source_name,
                    reconciliation_runs_table.c.file_sha256 == file_sha256,
                )
            )
        ).first()
        return _row_to_run(row) if row is not None else None

    async def create_run(
        self,
        *,
        run_id: UUID,
        source_name: str,
        file_sha256: str,
        as_of: datetime,
        started_at: datetime,
    ) -> ReconciliationRun:
        row = (
            await self._session.execute(
                insert(reconciliation_runs_table)
                .values(
                    id=run_id,
                    source_name=source_name,
                    file_sha256=file_sha256,
                    as_of=as_of,
                    started_at=started_at,
                    status=ReconStatus.RUNNING.value,
                    total_matched=0,
                    total_mismatch=0,
                )
                .returning(*reconciliation_runs_table.c)
            )
        ).one()
        return _row_to_run(row)

    async def insert_settlement_chunk(
        self,
        *,
        run_id: UUID,
        rows: Sequence[SettlementRow],
    ) -> int:
        if not rows:
            return 0
        await self._session.execute(
            insert(settlement_records_table),
            [
                {
                    "run_id": run_id,
                    "external_ref": r.external_ref,
                    "amount_minor": r.amount_minor,
                    "settled_at": r.settled_at,
                }
                for r in rows
            ],
        )
        return len(rows)

    async def compute_matches_and_mismatches(
        self,
        *,
        run_id: UUID,
        as_of: datetime,
        tolerance_hours: int,
        now: datetime,
    ) -> tuple[int, int]:
        """Execute SQL FULL OUTER JOIN reconciliation and persist mismatches."""
        tolerance_cutoff = as_of - timedelta(hours=tolerance_hours)

        # Insert all mismatches directly in SQL via INSERT ... SELECT
        insert_mismatches_sql = text(
            """
            WITH ledger AS (
                SELECT
                    e.id AS event_id,
                    e.idempotency_key AS ref,
                    le.amount_minor AS ledger_amount,
                    le.created_at AS posted_at
                FROM ledger_entries le
                JOIN events e ON e.id = le.event_id
                WHERE le.direction = 'DEBIT'
                  AND le.created_at <= :as_of
            ),
            settlement AS (
                SELECT
                    external_ref AS ref,
                    SUM(amount_minor)::BIGINT AS settled_amount
                FROM settlement_records
                WHERE run_id = :run_id
                GROUP BY external_ref
            ),
            joined AS (
                SELECT
                    l.event_id,
                    COALESCE(l.ref, s.ref) AS external_ref,
                    l.ledger_amount,
                    s.settled_amount,
                    l.posted_at
                FROM ledger l
                FULL OUTER JOIN settlement s ON l.ref = s.ref
            )
            INSERT INTO reconciliation_mismatches (
                run_id, event_id, external_ref, mismatch_type,
                ledger_amount, settled_amount, detected_at
            )
            SELECT
                :run_id,
                j.event_id,
                j.external_ref,
                CASE
                    WHEN j.ledger_amount IS NULL THEN 'MISSING_IN_LEDGER'
                    WHEN j.settled_amount IS NULL THEN 'MISSING_IN_SETTLEMENT'
                    ELSE 'AMOUNT_DIFF'
                END,
                j.ledger_amount,
                j.settled_amount,
                :now
            FROM joined j
            WHERE
                j.ledger_amount IS NULL
                OR (j.settled_amount IS NULL AND j.posted_at <= :tolerance_cutoff)
                OR (
                    j.ledger_amount IS NOT NULL
                    AND j.settled_amount IS NOT NULL
                    AND j.ledger_amount <> j.settled_amount
                )
            """
        )
        res = await self._session.execute(
            insert_mismatches_sql,
            {
                "run_id": run_id,
                "as_of": as_of,
                "tolerance_cutoff": tolerance_cutoff,
                "now": now,
            },
        )
        total_mismatch = int(getattr(res, "rowcount", 0) or 0)

        matched_sql = text(
            """
            WITH ledger AS (
                SELECT e.idempotency_key AS ref, le.amount_minor AS ledger_amount
                FROM ledger_entries le
                JOIN events e ON e.id = le.event_id
                WHERE le.direction = 'DEBIT'
                  AND le.created_at <= :as_of
            ),
            settlement AS (
                SELECT external_ref AS ref, SUM(amount_minor)::BIGINT AS settled_amount
                FROM settlement_records
                WHERE run_id = :run_id
                GROUP BY external_ref
            )
            SELECT COUNT(*)
            FROM ledger l
            JOIN settlement s ON l.ref = s.ref
            WHERE l.ledger_amount = s.settled_amount
            """
        )
        matched = (
            await self._session.execute(matched_sql, {"run_id": run_id, "as_of": as_of})
        ).scalar_one()
        return int(matched), total_mismatch

    async def finish_run(
        self,
        *,
        run_id: UUID,
        status: ReconStatus,
        total_matched: int,
        total_mismatch: int,
        finished_at: datetime,
    ) -> None:
        await self._session.execute(
            update(reconciliation_runs_table)
            .where(reconciliation_runs_table.c.id == run_id)
            .values(
                status=status.value,
                total_matched=total_matched,
                total_mismatch=total_mismatch,
                finished_at=finished_at,
            )
        )

    async def get_run(self, run_id: UUID) -> ReconciliationRun | None:
        row = (
            await self._session.execute(
                select(reconciliation_runs_table).where(reconciliation_runs_table.c.id == run_id)
            )
        ).first()
        return _row_to_run(row) if row is not None else None

    async def list_runs(self, limit: int = 50) -> list[ReconciliationRun]:
        rows = (
            await self._session.execute(
                select(reconciliation_runs_table)
                .order_by(desc(reconciliation_runs_table.c.started_at))
                .limit(max(1, min(limit, 200)))
            )
        ).all()
        return [_row_to_run(r) for r in rows]

    async def list_mismatches(
        self,
        *,
        run_id: UUID,
        mismatch_type: MismatchType | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Mismatch]:
        params: dict[str, Any] = {
            "run_id": run_id,
            "mismatch_type": mismatch_type.value if mismatch_type is not None else None,
            "limit": max(1, min(limit, 500)),
            "offset": max(0, offset),
        }
        sql = text(
            """
            SELECT
                m.id,
                m.run_id,
                m.event_id,
                m.external_ref,
                m.mismatch_type,
                m.ledger_amount,
                m.settled_amount,
                m.detected_at,
                a.score AS anomaly_score,
                a.is_anomaly
            FROM reconciliation_mismatches m
            LEFT JOIN LATERAL (
                SELECT score, is_anomaly
                FROM anomaly_scores
                WHERE mismatch_id = m.id
                ORDER BY scored_at DESC, id DESC
                LIMIT 1
            ) a ON TRUE
            WHERE m.run_id = :run_id
              AND (CAST(:mismatch_type AS TEXT) IS NULL OR m.mismatch_type = :mismatch_type)
            ORDER BY COALESCE(a.score, -1) DESC, m.id ASC
            LIMIT :limit OFFSET :offset
            """
        )
        rows = (await self._session.execute(sql, params)).all()
        return [
            Mismatch(
                id=int(r.id),
                run_id=r.run_id,
                event_id=r.event_id,
                external_ref=r.external_ref,
                mismatch_type=MismatchType(r.mismatch_type),
                ledger_amount=int(r.ledger_amount) if r.ledger_amount is not None else None,
                settled_amount=int(r.settled_amount) if r.settled_amount is not None else None,
                detected_at=r.detected_at,
                anomaly_score=float(r.anomaly_score) if r.anomaly_score is not None else None,
                is_anomaly=bool(r.is_anomaly) if r.is_anomaly is not None else None,
            )
            for r in rows
        ]

    async def mismatch_counts_by_type(self, run_id: UUID) -> dict[str, int]:
        rows = (
            await self._session.execute(
                select(
                    reconciliation_mismatches_table.c.mismatch_type,
                    func.count(),
                )
                .where(reconciliation_mismatches_table.c.run_id == run_id)
                .group_by(reconciliation_mismatches_table.c.mismatch_type)
            )
        ).all()
        return {str(mt): int(cnt) for mt, cnt in rows}
