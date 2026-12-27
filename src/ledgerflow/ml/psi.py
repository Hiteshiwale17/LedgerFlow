"""Population Stability Index (PSI) drift detector."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from ledgerflow.domain.enums import DriftStatus

EPSILON = 1e-6
MIN_DRIFT_SAMPLES = 30


@dataclass(frozen=True, slots=True)
class PSIResult:
    """PSI computation output including normalized histograms for UI overlay charts."""

    psi: float | None
    status: DriftStatus
    baseline_hist: list[float]
    current_hist: list[float]
    bin_edges: list[float]
    baseline_count: int = 0
    current_count: int = 0


def classify_psi(psi_value: float) -> DriftStatus:
    """Map PSI score to STABLE / WARNING / DRIFT using standard thresholds."""
    if psi_value < 0.1:
        return DriftStatus.STABLE
    if psi_value <= 0.25:
        return DriftStatus.WARNING
    return DriftStatus.DRIFT


def compute_psi(
    baseline: Sequence[float],
    current: Sequence[float],
    *,
    num_bins: int = 10,
    min_samples: int = MIN_DRIFT_SAMPLES,
    epsilon: float = EPSILON,
) -> PSIResult:
    """Compute PSI comparing baseline vs current samples using baseline quantile bins.

    Returns INSUFFICIENT_DATA with psi=None when either window has fewer than min_samples.
    """
    b_n = len(baseline)
    c_n = len(current)
    if b_n < min_samples or c_n < min_samples:
        return PSIResult(
            psi=None,
            status=DriftStatus.INSUFFICIENT_DATA,
            baseline_hist=[],
            current_hist=[],
            bin_edges=[],
            baseline_count=b_n,
            current_count=c_n,
        )

    b_arr = np.asarray(baseline, dtype=float)
    c_arr = np.asarray(current, dtype=float)

    quantiles = np.linspace(0.0, 1.0, num_bins + 1)
    edges = np.quantile(b_arr, quantiles)
    edges = np.unique(edges)

    if len(edges) < 2:
        val = float(edges[0])
        same = float(np.mean(np.isclose(c_arr, val)))
        if same >= 0.999:
            return PSIResult(
                psi=0.0,
                status=DriftStatus.STABLE,
                baseline_hist=[1.0],
                current_hist=[1.0],
                bin_edges=[val, val],
                baseline_count=b_n,
                current_count=c_n,
            )
        b_pct = np.array([1.0 - epsilon, epsilon])
        c_pct = np.array([max(epsilon, same), max(epsilon, 1.0 - same)])
        psi_val = float(np.sum((c_pct - b_pct) * np.log(c_pct / b_pct)))
        return PSIResult(
            psi=round(max(0.0, psi_val), 6),
            status=classify_psi(psi_val),
            baseline_hist=[round(float(x), 4) for x in b_pct],
            current_hist=[round(float(x), 4) for x in c_pct],
            bin_edges=[val - 0.5, val + 0.5],
            baseline_count=b_n,
            current_count=c_n,
        )

    hist_edges = edges.copy()
    hist_edges[0] = -np.inf
    hist_edges[-1] = np.inf

    b_counts, _ = np.histogram(b_arr, bins=hist_edges)
    c_counts, _ = np.histogram(c_arr, bins=hist_edges)

    b_frac = b_counts / max(b_counts.sum(), 1)
    c_frac = c_counts / max(c_counts.sum(), 1)

    b_smooth = np.clip(b_frac, epsilon, None)
    c_smooth = np.clip(c_frac, epsilon, None)
    b_smooth = b_smooth / b_smooth.sum()
    c_smooth = c_smooth / c_smooth.sum()

    psi_val = float(np.sum((c_smooth - b_smooth) * np.log(c_smooth / b_smooth)))
    psi_val = max(0.0, psi_val)
    return PSIResult(
        psi=round(psi_val, 6),
        status=classify_psi(psi_val),
        baseline_hist=[round(float(x), 4) for x in b_frac],
        current_hist=[round(float(x), 4) for x in c_frac],
        bin_edges=[round(float(x), 4) for x in edges],
        baseline_count=b_n,
        current_count=c_n,
    )
