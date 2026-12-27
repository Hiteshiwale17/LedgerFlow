"""Unit tests for retry policy, backoff bounds, Result, and generator determinism."""

from __future__ import annotations

import random

import pytest

from ledgerflow.domain.errors import PermanentError, RetryableError
from ledgerflow.domain.result import Err, Ok
from ledgerflow.domain.retry_policy import (
    backoff_full_jitter,
    backoff_upper_bound,
    should_retry,
)
from ledgerflow.generator.events import EventGenerator


def test_backoff_bounds_and_overflow_guard() -> None:
    rng = random.Random(123)
    for attempt in range(0, 1200, 10):
        delay = backoff_full_jitter(attempt, base=1.0, cap=60.0, rng=rng)
        assert 0.0 <= delay <= 60.0
    assert backoff_upper_bound(2000, 1.0, 60.0) == 60.0


def test_backoff_validation() -> None:
    with pytest.raises(ValueError):
        backoff_upper_bound(-1, 1.0, 60.0)
    with pytest.raises(ValueError):
        backoff_upper_bound(0, 0.0, 60.0)


def test_should_retry_matrix() -> None:
    assert should_retry(RetryableError("timeout"), attempts=1, max_attempts=5) is True
    assert should_retry(RetryableError("timeout"), attempts=5, max_attempts=5) is False
    assert should_retry(PermanentError("blocked"), attempts=1, max_attempts=5) is False
    assert should_retry(RuntimeError("unknown"), attempts=2, max_attempts=5) is True
    assert should_retry(RuntimeError("unknown"), attempts=5, max_attempts=5) is False


def test_result_helpers() -> None:
    ok: Ok[int] = Ok(10)
    assert ok.is_ok() and not ok.is_err()
    assert ok.map(lambda x: x * 2).unwrap_or(0) == 20
    err: Err[str] = Err("boom")
    assert err.is_err() and not err.is_ok()
    assert err.map(lambda x: x).unwrap_or(99) == 99


def test_generator_determinism() -> None:
    g1 = EventGenerator(seed=99, duplicate_rate=0.1, bad_data_rate=0.02)
    g2 = EventGenerator(seed=99, duplicate_rate=0.1, bad_data_rate=0.02)
    assert g1.generate_batch(50) == g2.generate_batch(50)
