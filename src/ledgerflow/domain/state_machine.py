"""Pure event lifecycle state machine."""

from __future__ import annotations

from types import MappingProxyType

from ledgerflow.domain.enums import EventStatus
from ledgerflow.domain.errors import InvalidTransition

TRANSITIONS: MappingProxyType[EventStatus, frozenset[EventStatus]] = MappingProxyType(
    {
        EventStatus.RECEIVED: frozenset({EventStatus.PROCESSING}),
        EventStatus.PROCESSING: frozenset(
            {EventStatus.POSTED, EventStatus.RECEIVED, EventStatus.DLQ}
        ),
        EventStatus.DLQ: frozenset({EventStatus.RECEIVED}),
        EventStatus.POSTED: frozenset(),
    }
)


def can_transition(current: EventStatus, target: EventStatus) -> bool:
    """Return True if transitioning from current to target is permitted."""
    return target in TRANSITIONS[current]


def transition(current: EventStatus, target: EventStatus) -> EventStatus:
    """Validate and return the next status, or raise InvalidTransition."""
    if not can_transition(current, target):
        raise InvalidTransition(current.value, target.value)
    return target
