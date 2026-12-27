"""Unit tests for the pure event lifecycle state machine."""

from __future__ import annotations

import pytest

from ledgerflow.domain.enums import EventStatus
from ledgerflow.domain.errors import InvalidTransition
from ledgerflow.domain.state_machine import TRANSITIONS, can_transition, transition

VALID_PAIRS = {
    (EventStatus.RECEIVED, EventStatus.PROCESSING),
    (EventStatus.PROCESSING, EventStatus.POSTED),
    (EventStatus.PROCESSING, EventStatus.RECEIVED),
    (EventStatus.PROCESSING, EventStatus.DLQ),
    (EventStatus.DLQ, EventStatus.RECEIVED),
}


@pytest.mark.parametrize("current", list(EventStatus))
@pytest.mark.parametrize("target", list(EventStatus))
def test_all_transition_pairs(current: EventStatus, target: EventStatus) -> None:
    expected = (current, target) in VALID_PAIRS
    assert can_transition(current, target) is expected
    if expected:
        assert transition(current, target) == target
    else:
        with pytest.raises(InvalidTransition):
            transition(current, target)


def test_posted_is_terminal() -> None:
    assert TRANSITIONS[EventStatus.POSTED] == frozenset()


def test_transitions_mapping_is_immutable() -> None:
    with pytest.raises(TypeError):
        TRANSITIONS[EventStatus.POSTED] = frozenset({EventStatus.RECEIVED})  # type: ignore[index]
