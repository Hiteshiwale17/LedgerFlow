"""Event processor protocol allowing tests to inject failures cleanly."""

from __future__ import annotations

from typing import Protocol

from ledgerflow.domain.models import Event


class EventProcessor(Protocol):
    """Processes a claimed event before ledger posting.

    Raises:
        RetryableError: Transient failure; event should be retried with backoff.
        PermanentError: Non-retryable failure; event should go to DLQ.
    """

    async def process(self, event: Event) -> None:
        """Validate/execute business logic for a single claimed event."""
        ...
