"""Prometheus and in-process operational counters."""

from __future__ import annotations

import threading

from prometheus_client import Counter, Gauge, Histogram, generate_latest

INGESTED_TOTAL = Counter(
    "ledgerflow_ingested_total",
    "Total unique events ingested",
)
DUPLICATES_TOTAL = Counter(
    "ledgerflow_duplicates_served_total",
    "Total idempotent replays served",
)
CONFLICTS_TOTAL = Counter(
    "ledgerflow_idempotency_conflicts_total",
    "Total idempotency conflicts (409)",
)
LOAD_SHED_TOTAL = Counter(
    "ledgerflow_load_shed_total",
    "Total events shed with 503 due to high watermark",
)
POSTED_TOTAL = Counter(
    "ledgerflow_posted_total",
    "Total events posted to double-entry ledger",
)
RETRIED_TOTAL = Counter(
    "ledgerflow_retried_total",
    "Total retryable failures scheduled for retry",
)
DLQ_TOTAL = Counter(
    "ledgerflow_dlq_total",
    "Total events moved to dead-letter queue",
)
MISMATCHES_TOTAL = Counter(
    "ledgerflow_recon_mismatches_total",
    "Total reconciliation mismatches detected",
    ["mismatch_type"],
)
QUEUE_DEPTH_GAUGE = Gauge(
    "ledgerflow_queue_depth",
    "Current in-memory bounded worker queue depth",
)
PROCESSING_LATENCY = Histogram(
    "ledgerflow_processing_latency_seconds",
    "End-to-end event processing latency (processed_at - received_at)",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 60.0),
)


class InProcessCounters:
    """Thread-safe snapshot counters mirrored to Prometheus."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.ingested = 0
        self.duplicates_served = 0
        self.conflicts = 0
        self.load_shed = 0
        self.posted = 0
        self.retried = 0
        self.dlq = 0

    def inc_ingested(self) -> None:
        INGESTED_TOTAL.inc()
        with self._lock:
            self.ingested += 1

    def inc_duplicate(self) -> None:
        DUPLICATES_TOTAL.inc()
        with self._lock:
            self.duplicates_served += 1

    def inc_conflict(self) -> None:
        CONFLICTS_TOTAL.inc()
        with self._lock:
            self.conflicts += 1

    def inc_load_shed(self) -> None:
        LOAD_SHED_TOTAL.inc()
        with self._lock:
            self.load_shed += 1

    def inc_posted(self, latency_seconds: float | None = None) -> None:
        POSTED_TOTAL.inc()
        if latency_seconds is not None and latency_seconds >= 0:
            PROCESSING_LATENCY.observe(latency_seconds)
        with self._lock:
            self.posted += 1

    def inc_retried(self) -> None:
        RETRIED_TOTAL.inc()
        with self._lock:
            self.retried += 1

    def inc_dlq(self) -> None:
        DLQ_TOTAL.inc()
        with self._lock:
            self.dlq += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "ingested": self.ingested,
                "duplicates_served": self.duplicates_served,
                "conflicts": self.conflicts,
                "load_shed": self.load_shed,
                "posted": self.posted,
                "retried": self.retried,
                "dlq": self.dlq,
            }


counters = InProcessCounters()


def render_prometheus_metrics() -> bytes:
    """Serialize Prometheus metrics in exposition format."""
    return bytes(generate_latest())
