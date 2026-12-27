"""ML anomaly scoring use case combining IsolationForest with content-addressed registry."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from ledgerflow.domain.models import AnomalyScoreRecord
from ledgerflow.generator.anomalies import generate_labelled_mismatches
from ledgerflow.ml.anomaly_model import AnomalyModel
from ledgerflow.ml.evaluation import evaluate_multi_seed, evaluate_time_split
from ledgerflow.ml.features import FEATURE_COLUMNS, build_feature_frame
from ledgerflow.ml.registry import ModelRegistry
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


class ScoreAnomalies:
    """Fits (if needed) an IsolationForest model and scores unscored mismatches idempotently."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        *,
        models_dir: str = "data/models",
        contamination: str | float = "auto",
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._registry = ModelRegistry(models_dir)
        self._contamination = contamination

    def _fit_and_register(
        self,
        rows: list[dict[str, Any]],
        *,
        force_synthetic_eval: bool = False,
    ) -> tuple[AnomalyModel, dict[str, Any]]:
        """Train and evaluate on time-ordered labelled data (DB labels or seeded benchmark)."""
        labelled_rows = [r for r in rows if r.get("true_label") is not None]
        if len(labelled_rows) >= 40 and not force_synthetic_eval:
            feat_df = build_feature_frame(labelled_rows)
            labels = np.array([int(r["true_label"]) for r in labelled_rows], dtype=int)
            timestamps = [r.get("event_time") or r.get("detected_at") for r in labelled_rows]
        else:
            # Harder synthetic labelled mismatches (~4.5% anomalies including subtle small diffs
            # + legitimate large partial-settlement mismatches).
            samples = generate_labelled_mismatches(count=1200, anomaly_rate=0.045, seed=42)
            sample_dicts = [
                {
                    "ledger_amount": s.ledger_amount,
                    "settled_amount": s.settled_amount,
                    "event_time": s.event_time,
                    "settled_at": s.settled_at,
                    "payer_txn_count_24h": s.payer_txn_count_24h,
                }
                for s in samples
            ]
            feat_df = build_feature_frame(sample_dicts)
            labels = np.array([s.label for s in samples], dtype=int)
            timestamps = [s.event_time for s in samples]

        model = AnomalyModel(
            contamination=self._contamination,
            n_estimators=200,
            random_state=42,
        )
        report = evaluate_time_split(model, feat_df, labels, timestamps, train_fraction=0.7)
        multi = evaluate_multi_seed(
            count=1200,
            anomaly_rate=0.045,
            contamination=self._contamination,
            n_estimators=200,
        )
        metrics_dict = report.to_dict()
        metrics_dict["multi_seed"] = multi
        version, _ = self._registry.save_model(
            model,
            metrics=metrics_dict,
            training_window={
                "train_max_time": report.train_max_time or "",
                "test_min_time": report.test_min_time or "",
            },
        )
        meta = self._registry.load_latest_metadata() or {
            "model_version": version,
            "metrics": metrics_dict,
        }
        return model, meta

    async def execute(self, *, retrain: bool = False) -> dict[str, Any]:
        loaded = None if retrain else self._registry.load_latest(expected_features=FEATURE_COLUMNS)

        async with self._uow_factory() as uow:
            all_rows = await uow.stats.list_all_mismatches_for_ml()
            if loaded is None:
                model, meta = self._fit_and_register(all_rows)
            else:
                model, meta = loaded

            unscored = await uow.stats.list_unscored_mismatches()
            if not unscored:
                return {
                    "scored_count": 0,
                    "anomalies_found": 0,
                    "model_version": model.model_version,
                    "metrics": meta.get("metrics", {}),
                }

            feat_df = build_feature_frame(unscored)
            scores = model.score(feat_df)
            preds = scores >= model.threshold
            now = self._clock.now()

            records = [
                AnomalyScoreRecord(
                    id=0,
                    mismatch_id=int(row["mismatch_id"]),
                    model_version=model.model_version,
                    score=float(scores[i]),
                    is_anomaly=bool(preds[i]),
                    scored_at=now,
                )
                for i, row in enumerate(unscored)
            ]
            inserted = await uow.stats.insert_anomaly_scores(records)
            await uow.commit()

        return {
            "scored_count": inserted,
            "anomalies_found": int(np.sum(preds)),
            "model_version": model.model_version,
            "metrics": meta.get("metrics", {}),
        }

    async def get_summary(
        self, *, only_anomalies: bool = False, limit: int = 200
    ) -> dict[str, Any]:
        meta = self._registry.load_latest_metadata()
        async with self._uow_factory() as uow:
            items = await uow.stats.list_anomaly_scores(only_anomalies=only_anomalies, limit=limit)

        # Build 10-bin score histogram from real scored items
        histogram: list[dict[str, Any]] = []
        if items:
            raw_scores = np.array([float(item["score"]) for item in items], dtype=float)
            counts, edges = np.histogram(raw_scores, bins=np.linspace(0.0, 1.0, 11))
            for i in range(len(counts)):
                histogram.append(
                    {
                        "bin": f"{edges[i]:.1f}-{edges[i + 1]:.1f}",
                        "start": round(float(edges[i]), 2),
                        "count": int(counts[i]),
                    }
                )

        scatter = [
            {
                "mismatch_id": item["mismatch_id"],
                "diff_ratio": item["diff_ratio"],
                "score": item["score"],
                "is_anomaly": item["is_anomaly"],
                "mismatch_type": item["mismatch_type"],
            }
            for item in items
        ]

        return {
            "model_version": meta.get("model_version") if meta else None,
            "threshold": meta.get("threshold") if meta else None,
            "metrics": meta.get("metrics", {}) if meta else {},
            "sklearn_version": meta.get("sklearn_version") if meta else None,
            "total_scored": len(items),
            "anomaly_count": sum(1 for i in items if i["is_anomaly"]),
            "items": items,
            "histogram": histogram,
            "scatter": scatter,
        }
