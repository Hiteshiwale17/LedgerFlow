"""ML tests: features, determinism, chronological 5-seed eval (>=50 anomalies), baselines."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from ledgerflow.generator.anomalies import generate_labelled_mismatches
from ledgerflow.ml.anomaly_model import AnomalyModel
from ledgerflow.ml.evaluation import evaluate_multi_seed, evaluate_time_split, time_based_split
from ledgerflow.ml.features import FEATURE_COLUMNS, build_feature_frame, build_feature_row
from ledgerflow.ml.registry import ModelRegistry


def test_feature_handling_missing_settlement() -> None:
    row = build_feature_row(
        {
            "ledger_amount": 50000,
            "settled_amount": None,
            "event_time": datetime(2026, 1, 1, 3, 0, tzinfo=UTC),
            "settled_at": datetime(2026, 1, 1, 5, 0, tzinfo=UTC),
            "payer_txn_count_24h": None,
        }
    )
    assert row["abs_diff"] == 50000.0
    assert row["diff_ratio"] == 1.0
    assert row["settlement_lag_hours"] == 2.0
    assert row["hour_of_day"] == 3.0
    assert row["payer_txn_count_24h"] == 0.0


@pytest.mark.ml
def test_anomaly_time_split_determinism_and_5seed_baselines() -> None:
    samples = generate_labelled_mismatches(count=1200, anomaly_rate=0.045, seed=42)
    dicts = [
        {
            "ledger_amount": s.ledger_amount,
            "settled_amount": s.settled_amount,
            "event_time": s.event_time,
            "settled_at": s.settled_at,
            "payer_txn_count_24h": s.payer_txn_count_24h,
        }
        for s in samples
    ]
    df = build_feature_frame(dicts)
    labels = np.array([s.label for s in samples], dtype=int)
    timestamps = [s.event_time for s in samples]

    # Strict chronological split
    _, _, _, _, tr_ts, te_ts = time_based_split(df, labels, timestamps, train_fraction=0.7)
    assert max(tr_ts) < min(te_ts)

    # Verify harder synthetic cases exist: small-diff anomalies & legit large diffs
    small_diff_anoms = [
        s
        for s in samples
        if s.label == 1
        and s.ledger_amount
        and s.settled_amount
        and abs(s.ledger_amount - s.settled_amount) / max(s.ledger_amount, s.settled_amount) < 0.2
    ]
    legit_large = [
        s
        for s in samples
        if s.label == 0
        and s.ledger_amount
        and s.settled_amount
        and abs(s.ledger_amount - s.settled_amount) / max(s.ledger_amount, s.settled_amount) > 0.7
    ]
    assert len(small_diff_anoms) >= 10
    assert len(legit_large) >= 10

    # Determinism check
    m1 = AnomalyModel(random_state=42, n_estimators=200)
    m2 = AnomalyModel(random_state=42, n_estimators=200)
    r1 = evaluate_time_split(m1, df, labels, timestamps)
    r2 = evaluate_time_split(m2, df, labels, timestamps)
    assert r1 == r2
    assert "flag_all" in r1.baselines
    assert "rule_diff_ratio_gt_08" in r1.baselines

    # 5-seed evaluation with >= 50 total held-out anomalies
    multi = evaluate_multi_seed(count=1200, anomaly_rate=0.045, n_estimators=200)
    assert len(multi["seeds"]) == 5
    assert multi["total_test_positives"] >= 50
    iso_f1 = multi["summary"]["isolation_forest"]["f1"]["mean"]
    flag_all_f1 = multi["summary"]["flag_all"]["f1"]["mean"]
    rule_f1 = multi["summary"]["rule_diff_ratio_gt_08"]["f1"]["mean"]
    assert iso_f1 > flag_all_f1
    assert iso_f1 > rule_f1


@pytest.mark.ml
def test_registry_hash_and_schema_guard(tmp_path: Path) -> None:
    samples = generate_labelled_mismatches(count=120, anomaly_rate=0.1, seed=7)
    df = build_feature_frame(
        [
            {
                "ledger_amount": s.ledger_amount,
                "settled_amount": s.settled_amount,
                "event_time": s.event_time,
                "settled_at": s.settled_at,
                "payer_txn_count_24h": s.payer_txn_count_24h,
            }
            for s in samples
        ]
    )
    model = AnomalyModel(random_state=42, n_estimators=50).fit(df)
    registry = ModelRegistry(tmp_path)
    version, artifact = registry.save_model(model, metrics={"precision": 0.9})
    assert artifact.exists()
    loaded = registry.load_latest(expected_features=FEATURE_COLUMNS)
    assert loaded is not None
    loaded_model, meta = loaded
    assert meta["model_version"] == version
    np.testing.assert_allclose(model.score(df), loaded_model.score(df))

    with pytest.raises(ValueError, match="schema mismatch"):
        registry.load_latest(expected_features=("abs_diff", "other_col"))
