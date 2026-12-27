"""Property-based tests using Hypothesis."""

from __future__ import annotations

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from ledgerflow.domain.enums import EventStatus
from ledgerflow.domain.money import Money
from ledgerflow.domain.retry_policy import backoff_full_jitter, backoff_upper_bound
from ledgerflow.domain.state_machine import TRANSITIONS, can_transition


@given(
    current=st.sampled_from(list(EventStatus)),
    target=st.sampled_from(list(EventStatus)),
)
def test_no_illegal_transition_accepted(current: EventStatus, target: EventStatus) -> None:
    if target not in TRANSITIONS[current]:
        assert not can_transition(current, target)
    else:
        assert can_transition(current, target)


@given(
    steps=st.lists(st.sampled_from(list(EventStatus)), min_size=1, max_size=30),
)
def test_sequence_never_leaves_posted(steps: list[EventStatus]) -> None:
    state = EventStatus.RECEIVED
    seen_posted = False
    for target in steps:
        if can_transition(state, target):
            state = target
        if state == EventStatus.POSTED:
            seen_posted = True
        if seen_posted:
            assert state == EventStatus.POSTED


@given(
    attempt=st.integers(min_value=0, max_value=1500),
    base=st.floats(min_value=0.01, max_value=10.0, allow_nan=False, allow_infinity=False),
    cap=st.floats(min_value=10.0, max_value=600.0, allow_nan=False, allow_infinity=False),
    seed=st.integers(min_value=0, max_value=10_000),
)
@settings(max_examples=150)
def test_backoff_always_within_bounds(attempt: int, base: float, cap: float, seed: int) -> None:
    rng = random.Random(seed)
    delay = backoff_full_jitter(attempt, base=base, cap=cap, rng=rng)
    upper = backoff_upper_bound(attempt, base=base, cap=cap)
    assert 0.0 <= delay <= upper <= cap
    upper_next = backoff_upper_bound(attempt + 1, base=base, cap=cap)
    assert upper_next >= upper


@given(
    a=st.integers(min_value=1, max_value=100_000_000),
    b=st.integers(min_value=1, max_value=100_000_000),
)
def test_money_add_sub_round_trip(a: int, b: int) -> None:
    ma = Money(a)
    mb = Money(b)
    assert (ma + mb - mb) == ma
    assert (ma + mb).minor == a + b
