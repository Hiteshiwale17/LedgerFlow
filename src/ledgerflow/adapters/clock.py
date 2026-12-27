"""Clock adapter implementations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


class SystemClock:
    """Real UTC wall clock."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FakeClock:
    """Deterministic controllable clock for unit and integration tests."""

    def __init__(self, initial: datetime | None = None) -> None:
        self._now = initial or datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float = 0.0, **kwargs: float) -> datetime:
        self._now = self._now + timedelta(seconds=seconds, **kwargs)
        return self._now

    def set(self, dt: datetime) -> None:
        self._now = dt
