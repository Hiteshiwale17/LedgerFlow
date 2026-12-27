"""PostgreSQL EventRepo adapter: idempotent insert, SKIP LOCKED claim, transitions, queries."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, desc, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ledgerflow.adapters.postgres.tables import (
    event_transitions_table,
    events_table,
    idempotency_keys_table,
)
from ledgerflow.domain.enums import EventStatus, EventType
from ledgerflow.domain.models import Event, EventTransition, InsertResult, NewEvent


def _row_to_event(row: Any) -> Event:
    return Event(
        id=row.id,
        idempotency_key=row.idempotency_key,
        event_type=EventType(row.event_type),
        payer_account=row.payer_account,
        payee_account=row.payee_account,
        amount_minor=int(row.amount_minor),
        currency=row.currency,
        payload=dict(row.payload) if row.payload is not None else {},
        status=EventStatus(row.status),
        attempts=int(row.attempts),
        next_attempt_at=row.next_attempt_at,
        last_error=row.last_error,
        locked_by=row.locked_by,
        locked_until=row.locked_until,
        version=int(row.version),
        received_at=row.received_at,
        processed_at=row.processed_at,
    )


def _row_to_transition(row: Any) -> EventTransition:
    return EventTransition(
        id=int(row.id),
        event_id=row.event_id,
        from_status=EventStatus(row.from_status) if row.from_status else None,
        to_status=EventStatus(row.to_status),
        reason=row.reason,
        worker_id=row.worker_id,
        at=row.at,
    )


class PostgresEventRepo:
    """Async PostgreSQL implementation of EventRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_absent(self, new_event: NewEvent) -> InsertResult:
        """Atomically insert event via ON CONFLICT DO NOTHING (no check-then-insert race)."""
        stmt = (
            pg_insert(events_table)
            .values(
                id=new_event.id,
                idempotency_key=new_event.idempotency_key,
                event_type=new_event.event_type.value,
                payer_account=new_event.payer_account,
                payee_account=new_event.payee_account,
                amount_minor=new_event.amount_minor,
                currency=new_event.currency,
                payload=new_event.payload,
                status=EventStatus.RECEIVED.value,
                attempts=0,
                next_attempt_at=new_event.received_at,
                received_at=new_event.received_at,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(events_table.c.id)
        )
        result = await self._session.execute(stmt)
        inserted_id = result.scalar_one_or_none()

        if inserted_id is not None:
            response_body = {
                "event_id": str(inserted_id),
                "status": EventStatus.RECEIVED.value,
            }
            await self._session.execute(
                insert(idempotency_keys_table).values(
                    key=new_event.idempotency_key,
                    request_hash=new_event.request_hash,
                    event_id=inserted_id,
                    response=response_body,
                    created_at=new_event.received_at,
                    expires_at=new_event.expires_at,
                )
            )
            await self.record_transition(
                event_id=inserted_id,
                from_status=None,
                to_status=EventStatus.RECEIVED,
                reason="ingested",
                worker_id=None,
                at=new_event.received_at,
            )
            return InsertResult(
                outcome="created",
                event_id=inserted_id,
                stored_response=response_body,
            )

        # Conflict occurred: read the winning idempotency key record.
        # Under READ COMMITTED, PostgreSQL waited for the winning INSERT transaction
        # to commit/rollback before resolving ON CONFLICT DO NOTHING, so this SELECT
        # sees the committed winning row immediately.
        existing = (
            await self._session.execute(
                select(
                    idempotency_keys_table.c.event_id,
                    idempotency_keys_table.c.request_hash,
                    idempotency_keys_table.c.response,
                ).where(idempotency_keys_table.c.key == new_event.idempotency_key)
            )
        ).first()

        if existing is None:
            # Event row was inserted directly without idempotency_keys entry.
            ev = (
                await self._session.execute(
                    select(events_table.c.id, events_table.c.status).where(
                        events_table.c.idempotency_key == new_event.idempotency_key
                    )
                )
            ).one()
            return InsertResult(
                outcome="duplicate_conflict",
                event_id=ev.id,
                stored_response={"event_id": str(ev.id), "status": str(ev.status)},
            )

        if existing.request_hash == new_event.request_hash:
            return InsertResult(
                outcome="duplicate_same",
                event_id=existing.event_id,
                stored_response=dict(existing.response),
            )
        return InsertResult(
            outcome="duplicate_conflict",
            event_id=existing.event_id,
            stored_response=dict(existing.response),
        )

    async def claim_batch(
        self,
        *,
        worker_id: str,
        batch_size: int,
        lease_seconds: int,
        now: datetime,
    ) -> list[Event]:
        """Atomically claim due RECEIVED events using FOR UPDATE SKIP LOCKED."""
        locked_until = now + timedelta(seconds=lease_seconds)
        query = text(
            """
            WITH picked AS (
                SELECT id
                FROM events
                WHERE status = 'RECEIVED'
                  AND next_attempt_at <= :now
                ORDER BY next_attempt_at ASC, received_at ASC
                LIMIT :batch_size
                FOR UPDATE SKIP LOCKED
            )
            UPDATE events AS e
            SET status = 'PROCESSING',
                locked_by = :worker_id,
                locked_until = :locked_until,
                attempts = e.attempts + 1,
                version = e.version + 1
            FROM picked
            WHERE e.id = picked.id
            RETURNING
                e.id, e.idempotency_key, e.event_type, e.payer_account,
                e.payee_account, e.amount_minor, e.currency, e.payload,
                e.status, e.attempts, e.next_attempt_at, e.last_error,
                e.locked_by, e.locked_until, e.version, e.received_at,
                e.processed_at
            """
        )
        rows = (
            await self._session.execute(
                query,
                {
                    "now": now,
                    "batch_size": batch_size,
                    "worker_id": worker_id,
                    "locked_until": locked_until,
                },
            )
        ).all()

        events = [_row_to_event(row) for row in rows]
        if events:
            await self._session.execute(
                insert(event_transitions_table),
                [
                    {
                        "event_id": ev.id,
                        "from_status": EventStatus.RECEIVED.value,
                        "to_status": EventStatus.PROCESSING.value,
                        "reason": f"claimed_attempt_{ev.attempts}",
                        "worker_id": worker_id,
                        "at": now,
                    }
                    for ev in events
                ],
            )
        return events

    async def mark_posted(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        now: datetime,
    ) -> Event | None:
        """Lock PROCESSING row owned by worker_id and mark POSTED; return None if lease lost."""
        locked = (
            await self._session.execute(
                select(events_table)
                .where(
                    and_(
                        events_table.c.id == event_id,
                        events_table.c.status == EventStatus.PROCESSING.value,
                        events_table.c.locked_by == worker_id,
                    )
                )
                .with_for_update()
            )
        ).first()
        if locked is None:
            return None

        updated = (
            await self._session.execute(
                update(events_table)
                .where(events_table.c.id == event_id)
                .values(
                    status=EventStatus.POSTED.value,
                    processed_at=now,
                    locked_by=None,
                    locked_until=None,
                    last_error=None,
                    version=events_table.c.version + 1,
                )
                .returning(*events_table.c)
            )
        ).one()

        await self.record_transition(
            event_id=event_id,
            from_status=EventStatus.PROCESSING,
            to_status=EventStatus.POSTED,
            reason="posted_to_ledger",
            worker_id=worker_id,
            at=now,
        )
        return _row_to_event(updated)

    async def release_for_retry(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        next_attempt_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        """Return PROCESSING row to RECEIVED with backoff if lease still owned."""
        result = await self._session.execute(
            update(events_table)
            .where(
                and_(
                    events_table.c.id == event_id,
                    events_table.c.status == EventStatus.PROCESSING.value,
                    events_table.c.locked_by == worker_id,
                )
            )
            .values(
                status=EventStatus.RECEIVED.value,
                next_attempt_at=next_attempt_at,
                last_error=error[:2000],
                locked_by=None,
                locked_until=None,
                version=events_table.c.version + 1,
            )
            .returning(events_table.c.id, events_table.c.attempts)
        )
        row = result.first()
        if row is None:
            return False

        await self.record_transition(
            event_id=event_id,
            from_status=EventStatus.PROCESSING,
            to_status=EventStatus.RECEIVED,
            reason=f"retry_scheduled_attempt_{row.attempts}: {error[:200]}",
            worker_id=worker_id,
            at=now,
        )
        return True

    async def release_lease_unprocessed(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        now: datetime,
        reason: str = "shutdown_release",
    ) -> bool:
        """Return an unprocessed claimed event back to RECEIVED immediately."""
        result = await self._session.execute(
            update(events_table)
            .where(
                and_(
                    events_table.c.id == event_id,
                    events_table.c.status == EventStatus.PROCESSING.value,
                    events_table.c.locked_by == worker_id,
                )
            )
            .values(
                status=EventStatus.RECEIVED.value,
                next_attempt_at=now,
                locked_by=None,
                locked_until=None,
                attempts=func.greatest(events_table.c.attempts - 1, 0),
                version=events_table.c.version + 1,
            )
            .returning(events_table.c.id)
        )
        if result.first() is None:
            return False

        await self.record_transition(
            event_id=event_id,
            from_status=EventStatus.PROCESSING,
            to_status=EventStatus.RECEIVED,
            reason=reason,
            worker_id=worker_id,
            at=now,
        )
        return True

    async def move_to_dlq(
        self,
        *,
        event_id: UUID,
        worker_id: str,
        error: str,
        now: datetime,
    ) -> Event | None:
        """Transition PROCESSING -> DLQ if lease still owned."""
        result = await self._session.execute(
            update(events_table)
            .where(
                and_(
                    events_table.c.id == event_id,
                    events_table.c.status == EventStatus.PROCESSING.value,
                    events_table.c.locked_by == worker_id,
                )
            )
            .values(
                status=EventStatus.DLQ.value,
                last_error=error[:2000],
                locked_by=None,
                locked_until=None,
                version=events_table.c.version + 1,
            )
            .returning(*events_table.c)
        )
        row = result.first()
        if row is None:
            return None

        await self.record_transition(
            event_id=event_id,
            from_status=EventStatus.PROCESSING,
            to_status=EventStatus.DLQ,
            reason=f"dlq: {error[:200]}",
            worker_id=worker_id,
            at=now,
        )
        return _row_to_event(row)

    async def reap_expired(self, *, now: datetime) -> int:
        """Recover PROCESSING events whose lease expired before completion."""
        result = await self._session.execute(
            update(events_table)
            .where(
                and_(
                    events_table.c.status == EventStatus.PROCESSING.value,
                    events_table.c.locked_until < now,
                )
            )
            .values(
                status=EventStatus.RECEIVED.value,
                next_attempt_at=now,
                locked_by=None,
                locked_until=None,
                last_error="Lease expired; reclaimed by reaper",
                version=events_table.c.version + 1,
            )
            .returning(events_table.c.id)
        )
        reaped_ids = [row.id for row in result.all()]
        if reaped_ids:
            await self._session.execute(
                insert(event_transitions_table),
                [
                    {
                        "event_id": eid,
                        "from_status": EventStatus.PROCESSING.value,
                        "to_status": EventStatus.RECEIVED.value,
                        "reason": "lease_expired_reaped",
                        "worker_id": "reaper",
                        "at": now,
                    }
                    for eid in reaped_ids
                ],
            )
        return len(reaped_ids)

    async def reset_for_replay(self, *, event_id: UUID, now: datetime) -> bool:
        """Reset a DLQ event back to RECEIVED with attempts=0 for replay."""
        result = await self._session.execute(
            update(events_table)
            .where(
                and_(
                    events_table.c.id == event_id,
                    events_table.c.status == EventStatus.DLQ.value,
                )
            )
            .values(
                status=EventStatus.RECEIVED.value,
                attempts=0,
                next_attempt_at=now,
                last_error=None,
                locked_by=None,
                locked_until=None,
                version=events_table.c.version + 1,
            )
            .returning(events_table.c.id)
        )
        if result.first() is None:
            return False

        await self.record_transition(
            event_id=event_id,
            from_status=EventStatus.DLQ,
            to_status=EventStatus.RECEIVED,
            reason="dlq_replay",
            worker_id="operator",
            at=now,
        )
        return True

    async def get(self, event_id: UUID) -> Event | None:
        row = (
            await self._session.execute(select(events_table).where(events_table.c.id == event_id))
        ).first()
        return _row_to_event(row) if row is not None else None

    async def get_by_key(self, idempotency_key: str) -> Event | None:
        row = (
            await self._session.execute(
                select(events_table).where(events_table.c.idempotency_key == idempotency_key)
            )
        ).first()
        return _row_to_event(row) if row is not None else None

    async def list_transitions(self, event_id: UUID) -> list[EventTransition]:
        rows = (
            await self._session.execute(
                select(event_transitions_table)
                .where(event_transitions_table.c.event_id == event_id)
                .order_by(event_transitions_table.c.at.asc(), event_transitions_table.c.id.asc())
            )
        ).all()
        return [_row_to_transition(row) for row in rows]

    async def list_events(
        self,
        *,
        status: EventStatus | None = None,
        event_type: EventType | None = None,
        account: str | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        cursor_received_at: datetime | None = None,
        cursor_id: UUID | None = None,
        limit: int = 50,
    ) -> list[Event]:
        """List events with filters and stable keyset pagination."""
        stmt = select(events_table)
        conditions: list[Any] = []
        if status is not None:
            conditions.append(events_table.c.status == status.value)
        if event_type is not None:
            conditions.append(events_table.c.event_type == event_type.value)
        if account:
            pattern = f"%{account.strip().lower()}%"
            conditions.append(
                or_(
                    events_table.c.payer_account.ilike(pattern),
                    events_table.c.payee_account.ilike(pattern),
                )
            )
        if search:
            q = search.strip()
            search_clauses: list[Any] = [
                events_table.c.idempotency_key.ilike(f"%{q}%"),
                events_table.c.payer_account.ilike(f"%{q}%"),
                events_table.c.payee_account.ilike(f"%{q}%"),
            ]
            try:
                parsed_uuid = UUID(q)
                search_clauses.append(events_table.c.id == parsed_uuid)
            except ValueError:
                pass
            conditions.append(or_(*search_clauses))
        if date_from is not None:
            conditions.append(events_table.c.received_at >= date_from)
        if date_to is not None:
            conditions.append(events_table.c.received_at <= date_to)
        if cursor_received_at is not None and cursor_id is not None:
            conditions.append(
                or_(
                    events_table.c.received_at < cursor_received_at,
                    and_(
                        events_table.c.received_at == cursor_received_at,
                        events_table.c.id < cursor_id,
                    ),
                )
            )

        if conditions:
            stmt = stmt.where(and_(*conditions))
        stmt = stmt.order_by(desc(events_table.c.received_at), desc(events_table.c.id)).limit(
            max(1, min(limit, 500))
        )
        rows = (await self._session.execute(stmt)).all()
        return [_row_to_event(row) for row in rows]

    async def count_pending(self) -> int:
        val = (
            await self._session.execute(
                select(func.count())
                .select_from(events_table)
                .where(events_table.c.status == EventStatus.RECEIVED.value)
            )
        ).scalar_one()
        return int(val)

    async def record_transition(
        self,
        *,
        event_id: UUID,
        from_status: EventStatus | None,
        to_status: EventStatus,
        reason: str | None,
        worker_id: str | None,
        at: datetime,
    ) -> None:
        await self._session.execute(
            insert(event_transitions_table).values(
                event_id=event_id,
                from_status=from_status.value if from_status else None,
                to_status=to_status.value,
                reason=reason,
                worker_id=worker_id,
                at=at,
            )
        )
