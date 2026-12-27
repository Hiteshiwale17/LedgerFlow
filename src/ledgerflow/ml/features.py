"""Feature extraction for reconciliation mismatch anomaly detection.

Missing value handling:
- Missing `ledger_amount` or `settled_amount` (e.g., MISSING_IN_LEDGER or
  MISSING_IN_SETTLEMENT) defaults to 0 so `abs_diff` equals the present amount
  and `diff_ratio` equals 1.0 (complete mismatch).
- Missing `event_time` falls back to `settled_at` or `detected_at`.
- `settlement_lag_hours` is clamped to >= 0.0.
- `payer_txn_count_24h` defaults to 0 for orphan bank rows with no ledger event.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pandas as pd

FEATURE_COLUMNS: tuple[str, ...] = (
    "abs_diff",
    "diff_ratio",
    "amount_log",
    "settlement_lag_hours",
    "hour_of_day",
    "payer_txn_count_24h",
)


def _as_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        cleaned = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def build_feature_row(row: Mapping[str, Any]) -> dict[str, float]:
    """Compute the 6 anomaly features for a single mismatch mapping."""
    ledger_raw = row.get("ledger_amount")
    settled_raw = row.get("settled_amount")
    ledger_amt = float(ledger_raw) if ledger_raw is not None else 0.0
    settled_amt = float(settled_raw) if settled_raw is not None else 0.0

    abs_diff = abs(ledger_amt - settled_amt)
    denom = max(ledger_amt, settled_amt, 1.0)
    diff_ratio = abs_diff / denom
    amount_log = math.log1p(max(ledger_amt, settled_amt, 0.0))

    event_time_raw = row.get("event_time") or row.get("settled_at") or row.get("detected_at")
    settled_at_raw = row.get("settled_at") or row.get("detected_at") or event_time_raw
    event_dt = _as_utc(event_time_raw)
    settled_dt = _as_utc(settled_at_raw)

    lag_hours = max(0.0, (settled_dt - event_dt).total_seconds() / 3600.0)
    hour_of_day = float(event_dt.hour)
    payer_cnt = float(row.get("payer_txn_count_24h") or 0.0)

    return {
        "abs_diff": abs_diff,
        "diff_ratio": diff_ratio,
        "amount_log": amount_log,
        "settlement_lag_hours": lag_hours,
        "hour_of_day": hour_of_day,
        "payer_txn_count_24h": payer_cnt,
    }


def build_feature_frame(rows: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Convert mismatch rows into a strictly ordered numeric DataFrame."""
    if not rows:
        return pd.DataFrame(columns=list(FEATURE_COLUMNS), dtype=float)
    records = [build_feature_row(r) for r in rows]
    return pd.DataFrame(records, columns=list(FEATURE_COLUMNS), dtype=float)
