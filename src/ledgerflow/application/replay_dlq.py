"""Dead-letter queue replay use case."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from uuid import UUID

from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class ReplayDLQ:
    """Resets selected or all DLQ events back to RECEIVED for safe idempotent replay."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(
        self,
        *,
        event_ids: Sequence[UUID] | None = None,
        replay_all: bool = False,
        limit: int = 200,
    ) -> list[UUID]:
        now = self._clock.now()
        replayed: list[UUID] = []

        async with self._uow_factory() as uow:
            target_ids: list[UUID] = []
            if replay_all or not event_ids:
                dlq_rows = await uow.dlq.list_dlq(only_unreplayed=False, limit=limit)
                seen: set[UUID] = set()
                for row in dlq_rows:
                    if row.event_id not in seen:
                        seen.add(row.event_id)
                        target_ids.append(row.event_id)
            else:
                target_ids = list(dict.fromkeys(event_ids))

            for eid in target_ids:
                ok = await uow.events.reset_for_replay(event_id=eid, now=now)
                if ok:
                    replayed.append(eid)

            if replayed:
                await uow.dlq.mark_replayed(event_ids=replayed, now=now)
            await uow.commit()

        return replayed
