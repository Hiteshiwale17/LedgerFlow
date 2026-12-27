"""Time-based ML evaluation (never random split) with baselines and 5-seed aggregation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

from ledgerflow.generator.anomalies import generate_labelled_mismatches
from ledgerflow.ml.anomaly_model import AnomalyModel
from ledgerflow.ml.features import build_feature_frame

EVAL_SEEDS: tuple[int, ...] = (42, 101, 202, 303, 404)


@dataclass(frozen=True, slots=True)
class BinaryMetrics:
    """Precision/recall/F1/PR-AUC metrics for one classifier or baseline."""

    name: str
    precision: float
    recall: float
    f1: float
    pr_auc: float
    tn: int
    fp: int
    fn: int
    tp: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "pr_auc": round(self.pr_auc, 4),
            "confusion_matrix": {"tn": self.tn, "fp": self.fp, "fn": self.fn, "tp": self.tp},
        }


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """Held-out evaluation metrics produced from a strict chronological split."""

    model_version: str
    train_size: int
    test_size: int
    train_positive_count: int
    test_positive_count: int
    threshold: float
    precision: float
    recall: float
    f1: float
    pr_auc: float
    tn: int
    fp: int
    fn: int
    tp: int
    train_max_time: str | None
    test_min_time: str | None
    baselines: dict[str, BinaryMetrics]
    multi_seed: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "model_version": self.model_version,
            "train_size": self.train_size,
            "test_size": self.test_size,
            "train_positive_count": self.train_positive_count,
            "test_positive_count": self.test_positive_count,
            "threshold": round(self.threshold, 4),
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "pr_auc": round(self.pr_auc, 4),
            "confusion_matrix": {"tn": self.tn, "fp": self.fp, "fn": self.fn, "tp": self.tp},
            "train_max_time": self.train_max_time,
            "test_min_time": self.test_min_time,
            "baselines": {k: v.to_dict() for k, v in self.baselines.items()},
        }
        if self.multi_seed is not None:
            data["multi_seed"] = self.multi_seed
        return data


def _compute_binary_metrics(
    name: str,
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_score: np.ndarray,
) -> BinaryMetrics:
    precision = float(precision_score(y_true, y_pred, zero_division=0))
    recall = float(recall_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))
    pr_auc = float(average_precision_score(y_true, y_score)) if len(np.unique(y_true)) >= 2 else 0.0
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    return BinaryMetrics(
        name=name,
        precision=precision,
        recall=recall,
        f1=f1,
        pr_auc=pr_auc,
        tn=tn,
        fp=fp,
        fn=fn,
        tp=tp,
    )


def time_based_split(
    df: pd.DataFrame,
    labels: np.ndarray,
    timestamps: list[Any],
    *,
    train_fraction: float = 0.7,
) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray, np.ndarray, list[Any], list[Any]]:
    """Split strictly chronologically (oldest train_fraction vs newest remainder)."""
    order = np.argsort(np.array([str(ts) for ts in timestamps]))
    n = len(order)
    split_idx = max(1, min(n - 1, int(n * train_fraction)))
    train_idx = order[:split_idx]
    test_idx = order[split_idx:]
    train_ts = [timestamps[i] for i in train_idx]
    test_ts = [timestamps[i] for i in test_idx]
    return (
        df.iloc[train_idx].reset_index(drop=True),
        df.iloc[test_idx].reset_index(drop=True),
        labels[train_idx],
        labels[test_idx],
        train_ts,
        test_ts,
    )


def choose_threshold_on_train(train_scores: np.ndarray, train_labels: np.ndarray) -> float:
    """Pick the threshold maximizing F1 on the training split only."""
    if len(np.unique(train_labels)) < 2:
        return 0.55
    best_thr = 0.55
    best_f1 = -1.0
    for thr in np.linspace(0.2, 0.9, 71):
        preds = (train_scores >= thr).astype(int)
        score = float(f1_score(train_labels, preds, zero_division=0))
        if score > best_f1:
            best_f1 = score
            best_thr = float(thr)
    return best_thr


def evaluate_time_split(
    model: AnomalyModel,
    features_df: pd.DataFrame,
    labels: np.ndarray,
    timestamps: list[Any],
    *,
    train_fraction: float = 0.7,
) -> EvaluationReport:
    """Train model on oldest 70% and evaluate on newest 30% alongside simple baselines."""
    if len(features_df) < 10:
        raise ValueError("Need at least 10 samples for time-based evaluation")
    x_tr, x_te, y_tr, y_te, tr_ts, te_ts = time_based_split(
        features_df, labels, timestamps, train_fraction=train_fraction
    )
    model.fit(x_tr)
    tr_scores = model.score(x_tr)
    threshold = choose_threshold_on_train(tr_scores, y_tr)
    model.threshold = threshold

    te_scores = model.score(x_te)
    te_preds = (te_scores >= threshold).astype(int)
    main = _compute_binary_metrics("isolation_forest", y_te, te_preds, te_scores)

    flag_all_pred = np.ones_like(y_te)
    flag_all_score = np.ones(len(y_te), dtype=float)
    baseline_flag_all = _compute_binary_metrics("flag_all", y_te, flag_all_pred, flag_all_score)

    diff_ratios = x_te["diff_ratio"].to_numpy(dtype=float)
    rule_pred = (diff_ratios > 0.8).astype(int)
    baseline_rule = _compute_binary_metrics(
        "rule_diff_ratio_gt_08",
        y_te,
        rule_pred,
        diff_ratios,
    )

    return EvaluationReport(
        model_version=model.model_version,
        train_size=len(x_tr),
        test_size=len(x_te),
        train_positive_count=int(np.sum(y_tr == 1)),
        test_positive_count=int(np.sum(y_te == 1)),
        threshold=threshold,
        precision=main.precision,
        recall=main.recall,
        f1=main.f1,
        pr_auc=main.pr_auc,
        tn=main.tn,
        fp=main.fp,
        fn=main.fn,
        tp=main.tp,
        train_max_time=str(max(tr_ts)) if tr_ts else None,
        test_min_time=str(min(te_ts)) if te_ts else None,
        baselines={
            "flag_all": baseline_flag_all,
            "rule_diff_ratio_gt_08": baseline_rule,
        },
    )


def _mean_std(vals: list[float]) -> dict[str, float]:
    arr = np.asarray(vals, dtype=float)
    return {"mean": round(float(np.mean(arr)), 4), "std": round(float(np.std(arr)), 4)}


def evaluate_multi_seed(
    *,
    seeds: tuple[int, ...] = EVAL_SEEDS,
    count: int = 1200,
    anomaly_rate: float = 0.045,
    contamination: str | float = "auto",
    n_estimators: int = 200,
) -> dict[str, Any]:
    """Evaluate IsolationForest and both baselines across multiple seeds (chronological split)."""
    methods: dict[str, dict[str, list[float]]] = {
        "isolation_forest": {"precision": [], "recall": [], "f1": [], "pr_auc": []},
        "flag_all": {"precision": [], "recall": [], "f1": [], "pr_auc": []},
        "rule_diff_ratio_gt_08": {"precision": [], "recall": [], "f1": [], "pr_auc": []},
    }
    total_test_positives = 0
    total_test_size = 0
    per_seed: list[dict[str, Any]] = []

    for seed in seeds:
        samples = generate_labelled_mismatches(count=count, anomaly_rate=anomaly_rate, seed=seed)
        feat_df = build_feature_frame(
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
        labels = np.array([s.label for s in samples], dtype=int)
        timestamps = [s.event_time for s in samples]
        m = AnomalyModel(
            contamination=contamination,
            n_estimators=n_estimators,
            random_state=seed,
        )
        rep = evaluate_time_split(m, feat_df, labels, timestamps, train_fraction=0.7)
        total_test_positives += rep.test_positive_count
        total_test_size += rep.test_size

        methods["isolation_forest"]["precision"].append(rep.precision)
        methods["isolation_forest"]["recall"].append(rep.recall)
        methods["isolation_forest"]["f1"].append(rep.f1)
        methods["isolation_forest"]["pr_auc"].append(rep.pr_auc)
        for bname in ("flag_all", "rule_diff_ratio_gt_08"):
            bm = rep.baselines[bname]
            methods[bname]["precision"].append(bm.precision)
            methods[bname]["recall"].append(bm.recall)
            methods[bname]["f1"].append(bm.f1)
            methods[bname]["pr_auc"].append(bm.pr_auc)

        per_seed.append(
            {
                "seed": seed,
                "test_positives": rep.test_positive_count,
                "precision": round(rep.precision, 4),
                "recall": round(rep.recall, 4),
                "f1": round(rep.f1, 4),
                "pr_auc": round(rep.pr_auc, 4),
            }
        )

    summary = {
        mname: {metric: _mean_std(vals) for metric, vals in mvals.items()}
        for mname, mvals in methods.items()
    }
    return {
        "seeds": list(seeds),
        "samples_per_seed": count,
        "total_test_size": total_test_size,
        "total_test_positives": total_test_positives,
        "summary": summary,
        "per_seed": per_seed,
    }
