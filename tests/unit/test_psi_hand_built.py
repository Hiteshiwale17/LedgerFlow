"""Hand-built PSI verification and drift-preset vs clean-data test."""

from __future__ import annotations

import math

import pytest

from ledgerflow.domain.enums import DriftStatus
from ledgerflow.generator.events import EventGenerator
from ledgerflow.ml.psi import compute_psi


def test_psi_hand_built_exact_value() -> None:
    # 10 equal bins: baseline = 10% each [0..99], current = 15% on first 5 bins, 5% on last 5 bins
    baseline = [float(i) for i in range(100)]
    current: list[float] = []
    for b in range(5):
        current.extend([b * 10.0 + 5.0] * 15)
    for b in range(5, 10):
        current.extend([b * 10.0 + 5.0] * 5)

    res = compute_psi(baseline, current, num_bins=10, min_samples=30)
    expected = 5 * (0.15 - 0.10) * math.log(0.15 / 0.10) + 5 * (0.05 - 0.10) * math.log(0.05 / 0.10)
    assert res.psi is not None
    assert res.psi == pytest.approx(expected, abs=0.01)
    assert res.status == DriftStatus.DRIFT


def test_drift_preset_moves_psi_above_025_and_clean_stays_stable() -> None:
    base = [
        e.amount_minor
        for e in EventGenerator(seed=10, duplicate_rate=0.0, drift_shift=False).generate_batch(500)
    ]
    clean = [
        e.amount_minor
        for e in EventGenerator(seed=11, duplicate_rate=0.0, drift_shift=False).generate_batch(500)
    ]
    shifted = [
        e.amount_minor
        for e in EventGenerator(seed=12, duplicate_rate=0.0, drift_shift=True).generate_batch(500)
    ]

    res_clean = compute_psi(base, clean, num_bins=10, min_samples=30)
    res_drift = compute_psi(base, shifted, num_bins=10, min_samples=30)

    assert res_clean.psi is not None and res_clean.status == DriftStatus.STABLE
    assert (
        res_drift.psi is not None and res_drift.psi > 0.25 and res_drift.status == DriftStatus.DRIFT
    )
