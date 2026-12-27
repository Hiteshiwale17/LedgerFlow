"""Domain enumerations (pure Python StrEnum)."""

from __future__ import annotations

from enum import StrEnum


class EventStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    POSTED = "POSTED"
    DLQ = "DLQ"


class EventType(StrEnum):
    PAYMENT = "PAYMENT"
    REFUND = "REFUND"
    REVERSAL = "REVERSAL"


class Direction(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class MismatchType(StrEnum):
    MISSING_IN_LEDGER = "MISSING_IN_LEDGER"
    MISSING_IN_SETTLEMENT = "MISSING_IN_SETTLEMENT"
    AMOUNT_DIFF = "AMOUNT_DIFF"


class ReplayResult(StrEnum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class ReconStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class DriftStatus(StrEnum):
    STABLE = "STABLE"
    WARNING = "WARNING"
    DRIFT = "DRIFT"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
