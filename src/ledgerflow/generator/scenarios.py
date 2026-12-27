"""Named simulator preset scenarios for one-click recruiter demos."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SimulatorScenario:
    """Preset parameter bundle for the built-in Simulator."""

    name: str
    title: str
    description: str
    rate: int
    duration_seconds: int
    duplicate_rate: float
    bad_data_rate: float
    retryable_failure_rate: float
    permanent_failure_rate: float
    burst_mode: bool
    anomaly_rate: float
    drift_shift: bool


SCENARIOS: dict[str, SimulatorScenario] = {
    "normal_day": SimulatorScenario(
        name="normal_day",
        title="Normal Day",
        description="Steady UPI traffic with light duplicates and occasional transient timeouts.",
        rate=25,
        duration_seconds=60,
        duplicate_rate=0.05,
        bad_data_rate=0.01,
        retryable_failure_rate=0.03,
        permanent_failure_rate=0.01,
        burst_mode=False,
        anomaly_rate=0.03,
        drift_shift=False,
    ),
    "black_friday_burst": SimulatorScenario(
        name="black_friday_burst",
        title="Black Friday Burst",
        description="High-throughput burst with elevated duplicate retries testing backpressure.",
        rate=150,
        duration_seconds=30,
        duplicate_rate=0.15,
        bad_data_rate=0.02,
        retryable_failure_rate=0.05,
        permanent_failure_rate=0.01,
        burst_mode=True,
        anomaly_rate=0.04,
        drift_shift=False,
    ),
    "flaky_bank": SimulatorScenario(
        name="flaky_bank",
        title="Flaky Bank",
        description="Frequent upstream timeouts demonstrating exponential backoff and DLQ routing.",
        rate=30,
        duration_seconds=45,
        duplicate_rate=0.08,
        bad_data_rate=0.01,
        retryable_failure_rate=0.35,
        permanent_failure_rate=0.08,
        burst_mode=False,
        anomaly_rate=0.05,
        drift_shift=False,
    ),
    "fraud_attempt": SimulatorScenario(
        name="fraud_attempt",
        title="Fraud Attempt",
        description="Elevated odd-hour high-value payments, payer bursts, and blocked accounts.",
        rate=40,
        duration_seconds=45,
        duplicate_rate=0.06,
        bad_data_rate=0.03,
        retryable_failure_rate=0.04,
        permanent_failure_rate=0.12,
        burst_mode=False,
        anomaly_rate=0.25,
        drift_shift=False,
    ),
    "drift": SimulatorScenario(
        name="drift",
        title="Distribution Drift",
        description="Shifts transaction amounts and hours upward so PSI crosses WARNING/DRIFT.",
        rate=40,
        duration_seconds=45,
        duplicate_rate=0.03,
        bad_data_rate=0.0,
        retryable_failure_rate=0.01,
        permanent_failure_rate=0.01,
        burst_mode=False,
        anomaly_rate=0.10,
        drift_shift=True,
    ),
}
