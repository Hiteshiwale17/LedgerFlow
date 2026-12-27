"""PostgreSQL StatsRepo adapter for KPIs, timeseries, heartbeats, settings, and ML tables."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import desc, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ledgerflow.adapters.postgres.tables import (
    anomaly_labels_table,
    anomaly_scores_table,
    drift_reports_table,
    metrics_snapshots_table,
    runtime_settings_table,
    worker_heartbeats_table,
)
from ledgerflow.domain.enums import DriftStatus
from ledgerflow.domain.models import (
    AnomalyScoreRecord,
    DriftReportRecord,
    MetricsSnapshot,
    WorkerHeartbeat,
)


class PostgresStatsRepo:
    """Async PostgreSQL implementation of StatsRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def upsert_heartbeat(self, hb: WorkerHeartbeat) -> None:
        stmt = (
            pg_insert(worker_heartbeats_table)
            .values(
                worker_id=hb.worker_id,
                started_at=hb.started_at,
                last_seen=hb.last_seen,
                processed_count=hb.processed_count,
                pid=hb.pid,
            )
            .on_conflict_do_update(
                index_elements=["worker_id"],
                set_={
                    "last_seen": hb.last_seen,
                    "processed_count": hb.processed_count,
                    "pid": hb.pid,
                },
            )
        )
        await self._session.execute(stmt)

    async def list_heartbeats(self) -> list[WorkerHeartbeat]:
        rows = (
            await self._session.execute(
                select(worker_heartbeats_table).order_by(desc(worker_heartbeats_table.c.last_seen))
            )
        ).all()
        return [
            WorkerHeartbeat(
                worker_id=r.worker_id,
                started_at=r.started_at,
                last_seen=r.last_seen,
                processed_count=int(r.processed_count),
                pid=int(r.pid),
            )
            for r in rows
        ]

    async def insert_snapshot(self, snapshot: MetricsSnapshot) -> None:
        await self._session.execute(
            insert(metrics_snapshots_table).values(
                ts=snapshot.ts,
                ingested=snapshot.ingested,
                posted=snapshot.posted,
                retried=snapshot.retried,
                dlq=snapshot.dlq,
                queue_depth=snapshot.queue_depth,
                p50_ms=snapshot.p50_ms,
                p95_ms=snapshot.p95_ms,
                p99_ms=snapshot.p99_ms,
                duplicates_served=snapshot.duplicates_served,
            )
        )

    async def get_overview(self, *, now: datetime) -> dict[str, Any]:
        counts_sql = text(
            """
            SELECT
                COUNT(*) AS total_ingested,
                COUNT(*) FILTER (WHERE status = 'POSTED') AS posted,
                COUNT(*) FILTER (WHERE status = 'RECEIVED') AS queued,
                COUNT(*) FILTER (WHERE status = 'PROCESSING') AS in_flight,
                COUNT(*) FILTER (WHERE status = 'DLQ') AS dlq,
                COALESCE(SUM(GREATEST(attempts - 1, 0)), 0) AS retries,
                COUNT(*) FILTER (
                    WHERE processed_at >= :one_min_ago AND status = 'POSTED'
                ) AS posted_1m,
                COALESCE(
                    percentile_cont(0.50) WITHIN GROUP (
                        ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000.0
                    ) FILTER (WHERE processed_at IS NOT NULL),
                    0
                ) AS p50_ms,
                COALESCE(
                    percentile_cont(0.95) WITHIN GROUP (
                        ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000.0
                    ) FILTER (WHERE processed_at IS NOT NULL),
                    0
                ) AS p95_ms,
                COALESCE(
                    percentile_cont(0.99) WITHIN GROUP (
                        ORDER BY EXTRACT(EPOCH FROM (processed_at - received_at)) * 1000.0
                    ) FILTER (WHERE processed_at IS NOT NULL),
                    0
                ) AS p99_ms
            FROM events
            """
        )
        one_min_ago = now - timedelta(seconds=60)
        row = (await self._session.execute(counts_sql, {"one_min_ago": one_min_ago})).one()

        dup_sql = text("SELECT COALESCE(MAX(duplicates_served), 0) FROM metrics_snapshots")
        dup_served = int((await self._session.execute(dup_sql)).scalar_one())

        active_workers_sql = text(
            "SELECT COUNT(*) FROM worker_heartbeats WHERE last_seen >= :cutoff"
        )
        active_workers = int(
            (
                await self._session.execute(
                    active_workers_sql, {"cutoff": now - timedelta(seconds=20)}
                )
            ).scalar_one()
        )

        ledger_sum_sql = text(
            """
            SELECT
                COALESCE(SUM(amount_minor) FILTER (WHERE direction = 'DEBIT'), 0) AS total_debit,
                COALESCE(SUM(amount_minor) FILTER (WHERE direction = 'CREDIT'), 0) AS total_credit
            FROM ledger_entries
            """
        )
        ls = (await self._session.execute(ledger_sum_sql)).one()

        total_ingested = int(row.total_ingested)
        dlq = int(row.dlq)
        error_rate = (dlq / total_ingested * 100.0) if total_ingested > 0 else 0.0
        throughput = round(int(row.posted_1m) / 60.0, 2)

        return {
            "ingested": total_ingested,
            "posted": int(row.posted),
            "queued": int(row.queued),
            "in_flight": int(row.in_flight),
            "dlq": dlq,
            "retries": int(row.retries),
            "duplicates_served": dup_served,
            "error_rate": round(error_rate, 2),
            "p50_ms": round(float(row.p50_ms), 2),
            "p95_ms": round(float(row.p95_ms), 2),
            "p99_ms": round(float(row.p99_ms), 2),
            "throughput_per_sec": throughput,
            "active_workers": active_workers,
            "ledger_debit_minor": int(ls.total_debit),
            "ledger_credit_minor": int(ls.total_credit),
            "ledger_balanced": int(ls.total_debit) == int(ls.total_credit),
            "ts": now.isoformat(),
        }

    async def get_timeseries(self, *, window_minutes: int, now: datetime) -> list[dict[str, Any]]:
        since = now - timedelta(minutes=window_minutes)
        if window_minutes <= 15:
            bucket_seconds = 10
        elif window_minutes <= 60:
            bucket_seconds = 60
        else:
            bucket_seconds = 300

        sql = text(
            """
            SELECT
                date_bin(
                    make_interval(secs => :bucket),
                    ts,
                    TIMESTAMPTZ '2026-01-01 00:00:00+00'
                ) AS bucket_ts,
                MAX(ingested)::BIGINT AS ingested,
                MAX(posted)::BIGINT AS posted,
                MAX(retried)::BIGINT AS retried,
                MAX(dlq)::BIGINT AS dlq,
                AVG(queue_depth)::DOUBLE PRECISION AS queue_depth,
                AVG(p50_ms)::DOUBLE PRECISION AS p50_ms,
                AVG(p95_ms)::DOUBLE PRECISION AS p95_ms,
                AVG(p99_ms)::DOUBLE PRECISION AS p99_ms,
                MAX(duplicates_served)::BIGINT AS duplicates_served
            FROM metrics_snapshots
            WHERE ts >= :since
            GROUP BY bucket_ts
            ORDER BY bucket_ts ASC
            """
        )
        rows = (await self._session.execute(sql, {"bucket": bucket_seconds, "since": since})).all()

        result: list[dict[str, Any]] = []
        prev_posted: int | None = None
        prev_ingested: int | None = None
        for r in rows:
            cur_posted = int(r.posted)
            cur_ingested = int(r.ingested)
            posted_rate = (
                max(0, cur_posted - prev_posted) / bucket_seconds
                if prev_posted is not None
                else 0.0
            )
            ingest_rate = (
                max(0, cur_ingested - prev_ingested) / bucket_seconds
                if prev_ingested is not None
                else 0.0
            )
            prev_posted = cur_posted
            prev_ingested = cur_ingested
            result.append(
                {
                    "ts": r.bucket_ts.isoformat(),
                    "ingested": cur_ingested,
                    "posted": cur_posted,
                    "ingest_rate": round(ingest_rate, 2),
                    "throughput": round(posted_rate, 2),
                    "retried": int(r.retried),
                    "dlq": int(r.dlq),
                    "queue_depth": round(float(r.queue_depth), 1),
                    "p50_ms": round(float(r.p50_ms), 2),
                    "p95_ms": round(float(r.p95_ms), 2),
                    "p99_ms": round(float(r.p99_ms), 2),
                    "duplicates_served": int(r.duplicates_served),
                }
            )
        return result

    async def get_setting(self, key: str) -> dict[str, Any] | None:
        val = (
            await self._session.execute(
                select(runtime_settings_table.c.value).where(runtime_settings_table.c.key == key)
            )
        ).scalar_one_or_none()
        return dict(val) if val is not None else None

    async def set_setting(self, key: str, value: dict[str, Any], now: datetime) -> None:
        stmt = (
            pg_insert(runtime_settings_table)
            .values(key=key, value=value, updated_at=now)
            .on_conflict_do_update(
                index_elements=["key"],
                set_={"value": value, "updated_at": now},
            )
        )
        await self._session.execute(stmt)

    async def list_unscored_mismatches(self, limit: int = 5000) -> list[dict[str, Any]]:
        sql = text(
            """
            SELECT
                m.id AS mismatch_id,
                m.run_id,
                m.event_id,
                m.external_ref,
                m.mismatch_type,
                m.ledger_amount,
                m.settled_amount,
                m.detected_at,
                e.payer_account,
                e.received_at AS event_time,
                COALESCE(sr.settled_at, m.detected_at) AS settled_at,
                COALESCE(
                    (
                        SELECT COUNT(*)
                        FROM events e2
                        WHERE e2.payer_account = e.payer_account
                          AND e2.received_at BETWEEN
                              e.received_at - INTERVAL '24 hours' AND e.received_at
                    ),
                    0
                ) AS payer_txn_count_24h,
                lbl.label AS true_label,
                lbl.kind AS anomaly_kind
            FROM reconciliation_mismatches m
            LEFT JOIN events e ON e.id = m.event_id
            LEFT JOIN LATERAL (
                SELECT settled_at
                FROM settlement_records
                WHERE run_id = m.run_id AND external_ref = m.external_ref
                ORDER BY settled_at DESC
                LIMIT 1
            ) sr ON TRUE
            LEFT JOIN LATERAL (
                SELECT label, kind
                FROM anomaly_labels al
                WHERE (al.mismatch_id = m.id)
                   OR (al.event_id IS NOT NULL AND al.event_id = m.event_id)
                ORDER BY al.id DESC
                LIMIT 1
            ) lbl ON TRUE
            WHERE NOT EXISTS (
                SELECT 1 FROM anomaly_scores s WHERE s.mismatch_id = m.id
            )
            ORDER BY m.detected_at ASC, m.id ASC
            LIMIT :limit
            """
        )
        rows = (await self._session.execute(sql, {"limit": limit})).all()
        return [dict(r._mapping) for r in rows]

    async def list_all_mismatches_for_ml(self) -> list[dict[str, Any]]:
        sql = text(
            """
            SELECT
                m.id AS mismatch_id,
                m.run_id,
                m.event_id,
                m.external_ref,
                m.mismatch_type,
                m.ledger_amount,
                m.settled_amount,
                m.detected_at,
                e.payer_account,
                e.received_at AS event_time,
                COALESCE(sr.settled_at, m.detected_at) AS settled_at,
                COALESCE(
                    (
                        SELECT COUNT(*)
                        FROM events e2
                        WHERE e2.payer_account = e.payer_account
                          AND e2.received_at BETWEEN
                              e.received_at - INTERVAL '24 hours' AND e.received_at
                    ),
                    0
                ) AS payer_txn_count_24h,
                lbl.label AS true_label,
                lbl.kind AS anomaly_kind
            FROM reconciliation_mismatches m
            LEFT JOIN events e ON e.id = m.event_id
            LEFT JOIN LATERAL (
                SELECT settled_at
                FROM settlement_records
                WHERE run_id = m.run_id AND external_ref = m.external_ref
                ORDER BY settled_at DESC
                LIMIT 1
            ) sr ON TRUE
            LEFT JOIN LATERAL (
                SELECT label, kind
                FROM anomaly_labels al
                WHERE (al.mismatch_id = m.id)
                   OR (al.event_id IS NOT NULL AND al.event_id = m.event_id)
                ORDER BY al.id DESC
                LIMIT 1
            ) lbl ON TRUE
            ORDER BY COALESCE(e.received_at, m.detected_at) ASC, m.id ASC
            """
        )
        rows = (await self._session.execute(sql)).all()
        return [dict(r._mapping) for r in rows]

    async def insert_anomaly_scores(self, scores: Sequence[AnomalyScoreRecord]) -> int:
        if not scores:
            return 0
        stmt = (
            pg_insert(anomaly_scores_table)
            .values(
                [
                    {
                        "mismatch_id": s.mismatch_id,
                        "model_version": s.model_version,
                        "score": s.score,
                        "is_anomaly": s.is_anomaly,
                        "scored_at": s.scored_at,
                    }
                    for s in scores
                ]
            )
            .on_conflict_do_nothing(constraint="uq_anomaly_mismatch_model")
        )
        res = await self._session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)

    async def list_anomaly_scores(
        self,
        *,
        only_anomalies: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        sql = text(
            """
            SELECT
                s.id,
                s.mismatch_id,
                s.model_version,
                s.score,
                s.is_anomaly,
                s.scored_at,
                m.run_id,
                m.event_id,
                m.external_ref,
                m.mismatch_type,
                m.ledger_amount,
                m.settled_amount,
                m.detected_at,
                e.payer_account
            FROM anomaly_scores s
            JOIN reconciliation_mismatches m ON m.id = s.mismatch_id
            LEFT JOIN events e ON e.id = m.event_id
            WHERE (:only_anomalies = FALSE OR s.is_anomaly = TRUE)
            ORDER BY s.score DESC, s.id DESC
            LIMIT :limit
            """
        )
        rows = (
            await self._session.execute(
                sql,
                {
                    "only_anomalies": only_anomalies,
                    "limit": max(1, min(limit, 1000)),
                },
            )
        ).all()
        items: list[dict[str, Any]] = []
        for r in rows:
            ledger_amt = int(r.ledger_amount) if r.ledger_amount is not None else 0
            settled_amt = int(r.settled_amount) if r.settled_amount is not None else 0
            abs_diff = abs(ledger_amt - settled_amt)
            denom = max(ledger_amt, settled_amt, 1)
            items.append(
                {
                    "id": int(r.id),
                    "mismatch_id": int(r.mismatch_id),
                    "model_version": r.model_version,
                    "score": round(float(r.score), 4),
                    "is_anomaly": bool(r.is_anomaly),
                    "scored_at": r.scored_at.isoformat(),
                    "run_id": str(r.run_id),
                    "event_id": str(r.event_id) if r.event_id else None,
                    "external_ref": r.external_ref,
                    "mismatch_type": r.mismatch_type,
                    "ledger_amount": int(r.ledger_amount) if r.ledger_amount is not None else None,
                    "settled_amount": int(r.settled_amount)
                    if r.settled_amount is not None
                    else None,
                    "abs_diff": abs_diff,
                    "diff_ratio": round(abs_diff / denom, 4),
                    "payer_account": r.payer_account,
                }
            )
        return items

    async def insert_drift_report(self, report: DriftReportRecord) -> DriftReportRecord:
        row = (
            await self._session.execute(
                insert(drift_reports_table)
                .values(
                    feature=report.feature,
                    psi=report.psi,
                    status=report.status.value,
                    window_start=report.window_start,
                    window_end=report.window_end,
                    baseline_hist=report.baseline_hist,
                    current_hist=report.current_hist,
                    bin_edges=report.bin_edges,
                    created_at=report.created_at,
                )
                .returning(*drift_reports_table.c)
            )
        ).one()
        return DriftReportRecord(
            id=int(row.id),
            feature=row.feature,
            psi=float(row.psi) if row.psi is not None else None,
            status=DriftStatus(row.status),
            window_start=row.window_start,
            window_end=row.window_end,
            created_at=row.created_at,
            baseline_hist=list(row.baseline_hist or []),
            current_hist=list(row.current_hist or []),
            bin_edges=list(row.bin_edges or []),
        )

    async def list_drift_reports(self, limit: int = 120) -> list[DriftReportRecord]:
        rows = (
            await self._session.execute(
                select(drift_reports_table)
                .order_by(desc(drift_reports_table.c.created_at), desc(drift_reports_table.c.id))
                .limit(max(1, min(limit, 500)))
            )
        ).all()
        return [
            DriftReportRecord(
                id=int(r.id),
                feature=r.feature,
                psi=float(r.psi) if r.psi is not None else None,
                status=DriftStatus(r.status),
                window_start=r.window_start,
                window_end=r.window_end,
                created_at=r.created_at,
                baseline_hist=list(r.baseline_hist or []),
                current_hist=list(r.current_hist or []),
                bin_edges=list(r.bin_edges or []),
            )
            for r in rows
        ]

    async def get_drift_feature_values(
        self,
        *,
        baseline_start: datetime,
        baseline_end: datetime,
        current_start: datetime,
        current_end: datetime,
    ) -> dict[str, tuple[list[float], list[float]]]:
        ev_sql = text(
            """
            SELECT amount_minor, EXTRACT(HOUR FROM received_at) AS hour_of_day
            FROM events
            WHERE received_at >= :start AND received_at < :end
            ORDER BY received_at ASC
            """
        )
        b_rows = (
            await self._session.execute(ev_sql, {"start": baseline_start, "end": baseline_end})
        ).all()
        c_rows = (
            await self._session.execute(ev_sql, {"start": current_start, "end": current_end})
        ).all()

        epm_sql = text(
            """
            SELECT COUNT(*)::DOUBLE PRECISION AS cnt
            FROM events
            WHERE received_at >= :start AND received_at < :end
            GROUP BY date_trunc('minute', received_at)
            ORDER BY date_trunc('minute', received_at) ASC
            """
        )
        b_epm = [
            float(r.cnt)
            for r in (
                await self._session.execute(epm_sql, {"start": baseline_start, "end": baseline_end})
            ).all()
        ]
        c_epm = [
            float(r.cnt)
            for r in (
                await self._session.execute(epm_sql, {"start": current_start, "end": current_end})
            ).all()
        ]

        return {
            "amount_minor": (
                [float(r.amount_minor) for r in b_rows],
                [float(r.amount_minor) for r in c_rows],
            ),
            "hour_of_day": (
                [float(r.hour_of_day) for r in b_rows],
                [float(r.hour_of_day) for r in c_rows],
            ),
            "events_per_minute": (b_epm, c_epm),
        }

    async def insert_anomaly_label(
        self,
        *,
        event_id: UUID | None,
        mismatch_id: int | None,
        label: int,
        kind: str,
        created_at: datetime,
    ) -> None:
        await self._session.execute(
            insert(anomaly_labels_table).values(
                event_id=event_id,
                mismatch_id=mismatch_id,
                label=label,
                kind=kind,
                created_at=created_at,
            )
        )
