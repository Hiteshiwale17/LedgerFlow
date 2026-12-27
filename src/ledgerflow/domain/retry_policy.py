"""Pure retry policy with full-jitter exponential backoff."""

from __future__ import annotations

import random

from ledgerflow.domain.errors import PermanentError, RetryableError


def backoff_upper_bound(attempt: int, base: float, cap: float) -> float:
    """Return min(cap, base * 2**attempt) safely guarded against overflow."""
    if attempt < 0:
        raise ValueError(f"attempt must be >= 0, got {attempt}")
    if base <= 0 or cap <= 0:
        raise ValueError("base and cap must be positive")
    # Guard against huge exponents (2**1024 overflows float)
    if attempt >= 1000:
        return cap
    try:
        raw = base * (2.0**attempt)
    except OverflowError:
        return cap
    return min(cap, raw)


def backoff_full_jitter(
    attempt: int,
    base: float,
    cap: float,
    rng: random.Random,
) -> float:
    """Return a jittered retry delay in [0, min(cap, base * 2**attempt)]."""
    upper = backoff_upper_bound(attempt, base, cap)
    return rng.uniform(0.0, upper)


def should_retry(error: BaseException, attempts: int, max_attempts: int) -> bool:
    """Decide whether a failed event should be retried or moved to DLQ."""
    if isinstance(error, PermanentError):
        return False
    if isinstance(error, RetryableError):
        return attempts < max_attempts
    # Unknown errors are treated conservatively as retryable up to max_attempts
    return attempts < max_attempts
