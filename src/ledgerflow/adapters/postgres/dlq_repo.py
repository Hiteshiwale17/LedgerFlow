"""PostgreSQL DLQRepo adapter."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ledgerflow.adapters.postgres.tables import dead_letter_events_table
from ledgerflow.domain.enums import ReplayResult
from ledgerflow.domain.models import DLQRecord


def _row_to_dlq(row: Any) -> DLQRecord:
    return DLQRecord(
        id=int(row.id),
        event_id=row.event_id,
        error=row.error,
        attempts=int(row.attempts),
        failed_at=row.failed_at,
        replayed_at=row.replayed_at,
        replay_result=ReplayResult(row.replay_result) if row.replay_result else None,
        replay_count=int(getattr(row, "replay_count", 0) or 0),
    )


class PostgresDLQRepo:
    """Async PostgreSQL implementation of DLQRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(
        self,
        *,
        event_id: UUID,
        error: str,
        attempts: int,
        failed_at: datetime,
    ) -> DLQRecord:
        """Upsert DLQ entry so each event_id has strictly one row even after failed replays."""
        stmt = pg_insert(dead_letter_events_table).values(
            event_id=event_id,
            error=error[:2000],
            attempts=attempts,
            failed_at=failed_at,
        )
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=["event_id"],
            set_={
                "error": stmt.excluded.error,
                "attempts": stmt.excluded.attempts,
                "failed_at": stmt.excluded.failed_at,
                "replay_result": text(
                    "CASE WHEN dead_letter_events.replayed_at IS NOT NULL "
                    "THEN 'FAILED' ELSE dead_letter_events.replay_result END"
                ),
            },
        ).returning(*dead_letter_events_table.c)
        row = (await self._session.execute(upsert_stmt)).one()
        return _row_to_dlq(row)

    async def list_dlq(
        self,
        *,
        replay_result: ReplayResult | None = None,
        only_unreplayed: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DLQRecord]:
        stmt = select(dead_letter_events_table)
        if replay_result is not None:
            stmt = stmt.where(dead_letter_events_table.c.replay_result == replay_result.value)
        if only_unreplayed:
            stmt = stmt.where(dead_letter_events_table.c.replayed_at.is_(None))
        stmt = (
            stmt.order_by(desc(dead_letter_events_table.c.failed_at))
            .limit(max(1, min(limit, 500)))
            .offset(max(0, offset))
        )
        rows = (await self._session.execute(stmt)).all()
        return [_row_to_dlq(r) for r in rows]

    async def mark_replayed(
        self,
        *,
        event_ids: Sequence[UUID],
        now: datetime,
    ) -> list[UUID]:
        if not event_ids:
            return []
        result = await self._session.execute(
            text(
                """
                WITH latest AS (
                    SELECT DISTINCT ON (event_id) id
                    FROM dead_letter_events
                    WHERE event_id = ANY(:ids)
                    ORDER BY event_id, failed_at DESC, id DESC
                )
                UPDATE dead_letter_events d
                SET replayed_at = :now,
                    replay_result = NULL,
                    replay_count = d.replay_count + 1
                FROM latest
                WHERE d.id = latest.id
                RETURNING d.event_id
                """
            ),
            {"ids": list(event_ids), "now": now},
        )
        return [row.event_id for row in result.all()]

    async def record_replay_outcome(
        self,
        *,
        event_id: UUID,
        result: ReplayResult,
    ) -> None:
        latest_id = (
            await self._session.execute(
                select(dead_letter_events_table.c.id)
                .where(
                    dead_letter_events_table.c.event_id == event_id,
                    dead_letter_events_table.c.replayed_at.is_not(None),
                )
                .order_by(
                    desc(dead_letter_events_table.c.replayed_at),
                    desc(dead_letter_events_table.c.id),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest_id is None:
            return
        await self._session.execute(
            update(dead_letter_events_table)
            .where(dead_letter_events_table.c.id == latest_id)
            .values(replay_result=result.value)
        )

    async def count(self) -> int:
        val = (
            await self._session.execute(
                select(func.count())
                .select_from(dead_letter_events_table)
                .where(
                    (dead_letter_events_table.c.replay_result.is_(None))
                    | (dead_letter_events_table.c.replay_result == ReplayResult.FAILED.value)
                )
            )
        ).scalar_one()
        return int(val)
