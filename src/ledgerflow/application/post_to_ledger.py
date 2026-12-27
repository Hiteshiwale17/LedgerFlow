"""Atomic double-entry ledger posting use case."""

from __future__ import annotations

from collections.abc import Callable

from ledgerflow.domain.enums import ReplayResult
from ledgerflow.domain.models import Event
from ledgerflow.observability.metrics import counters
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class PostToLedger:
    """Posts balanced DEBIT/CREDIT entries and marks event POSTED in one transaction."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, event: Event, *, worker_id: str) -> bool:
        """Return True if posted, False if lease was lost before commit."""
        now = self._clock.now()
        async with self._uow_factory() as uow:
            posted_event = await uow.events.mark_posted(
                event_id=event.id,
                worker_id=worker_id,
                now=now,
            )
            if posted_event is None:
                # Lease expired or stolen by another worker; abort silently.
                await uow.rollback()
                return False

            await uow.ledger.post_entries(
                event_id=posted_event.id,
                payer_account=posted_event.payer_account,
                payee_account=posted_event.payee_account,
                amount_minor=posted_event.amount_minor,
                currency=posted_event.currency,
                created_at=now,
            )
            # If this event was previously replayed from DLQ, mark SUCCESS
            await uow.dlq.record_replay_outcome(
                event_id=posted_event.id,
                result=ReplayResult.SUCCESS,
            )
            await uow.commit()

        latency = (now - event.received_at).total_seconds()
        counters.inc_posted(latency_seconds=latency)
        return True
