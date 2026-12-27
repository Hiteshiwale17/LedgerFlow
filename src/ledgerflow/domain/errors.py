"""Domain exception hierarchy.

Every operational failure is classified as RetryableError or PermanentError
so workers never swallow exceptions or guess retry semantics.
"""

from __future__ import annotations


class LedgerFlowError(Exception):
    """Base error for all LedgerFlow domain and application errors."""

    def __init__(self, message: str, *, code: str = "LEDGERFLOW_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class RetryableError(LedgerFlowError):
    """Transient error; event may be retried with backoff."""

    def __init__(self, message: str, *, code: str = "RETRYABLE_ERROR") -> None:
        super().__init__(message, code=code)


class PermanentError(LedgerFlowError):
    """Non-retryable error; event goes straight to the dead-letter queue."""

    def __init__(self, message: str, *, code: str = "PERMANENT_ERROR") -> None:
        super().__init__(message, code=code)


class ConflictError(LedgerFlowError):
    """Idempotency key reused with a different payload hash."""

    def __init__(self, message: str, *, code: str = "IDEMPOTENCY_CONFLICT") -> None:
        super().__init__(message, code=code)


class InvalidTransition(LedgerFlowError):
    """Attempted an illegal event status transition."""

    def __init__(self, current: str, target: str) -> None:
        super().__init__(
            f"Invalid status transition: {current} -> {target}",
            code="INVALID_TRANSITION",
        )
        self.current = current
        self.target = target


class LeaseLostError(LedgerFlowError):
    """Worker attempted to commit work after losing its lease."""

    def __init__(self, event_id: str, worker_id: str) -> None:
        super().__init__(
            f"Lease lost for event {event_id} by worker {worker_id}",
            code="LEASE_LOST",
        )
        self.event_id = event_id
        self.worker_id = worker_id


class ValidationFailure(PermanentError):
    """Domain validation failed."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="VALIDATION_FAILURE")


class AlreadyRunningError(LedgerFlowError):
    """Exclusive job (e.g. reconciliation) is already running."""

    def __init__(self, message: str = "Another reconciliation run is already active") -> None:
        super().__init__(message, code="ALREADY_RUNNING")


class AlreadyReconciledError(LedgerFlowError):
    """Settlement file with the same source and SHA-256 was already reconciled."""

    def __init__(self, source_name: str, file_sha256: str) -> None:
        super().__init__(
            f"Settlement file '{source_name}' ({file_sha256[:12]}...) was already reconciled",
            code="ALREADY_RECONCILED",
        )
        self.source_name = source_name
        self.file_sha256 = file_sha256


class OverloadError(LedgerFlowError):
    """System is overloaded; shed load early with HTTP 503."""

    def __init__(self, retry_after: int = 5) -> None:
        super().__init__("Ingestion queue is above high watermark", code="OVERLOADED")
        self.retry_after = retry_after
