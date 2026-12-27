"""Deterministic IsolationForest anomaly model wrapper."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ledgerflow.ml.features import FEATURE_COLUMNS


@dataclass
class AnomalyModel:
    """Scaled IsolationForest model outputting normalized scores in [0, 1].

    Higher score means more anomalous.
    """

    contamination: str | float = "auto"
    n_estimators: int = 200
    random_state: int = 42
    feature_columns: tuple[str, ...] = FEATURE_COLUMNS
    threshold: float = 0.55
    score_min: float = 0.0
    score_max: float = 1.0
    pipeline: Pipeline | None = field(default=None, repr=False)
    model_version: str = "unfitted"

    def _build_pipeline(self) -> Pipeline:
        return Pipeline(
            steps=[
                ("scaler", StandardScaler()),
                (
                    "iso",
                    IsolationForest(
                        n_estimators=self.n_estimators,
                        contamination=self.contamination,
                        random_state=self.random_state,
                    ),
                ),
            ]
        )

    def fit(self, df: pd.DataFrame) -> AnomalyModel:
        """Fit scaler + IsolationForest on feature DataFrame."""
        if df.empty:
            raise ValueError("Cannot fit AnomalyModel on empty DataFrame")
        x = df[list(self.feature_columns)].to_numpy(dtype=float)
        pipe = self._build_pipeline()
        pipe.fit(x)
        raw = -pipe.decision_function(x)  # higher = more anomalous
        self.score_min = float(np.min(raw))
        self.score_max = float(np.max(raw))
        if abs(self.score_max - self.score_min) < 1e-9:
            self.score_max = self.score_min + 1.0
        self.pipeline = pipe
        # Compute deterministic version hash from config + training shape + bounds
        sig = json.dumps(
            {
                "features": list(self.feature_columns),
                "n_estimators": self.n_estimators,
                "contamination": str(self.contamination),
                "random_state": self.random_state,
                "n_rows": int(len(df)),
                "score_min": round(self.score_min, 6),
                "score_max": round(self.score_max, 6),
            },
            sort_keys=True,
        ).encode("utf-8")
        self.model_version = f"iforest-{hashlib.sha256(sig).hexdigest()[:10]}"
        return self

    def score(self, df: pd.DataFrame) -> np.ndarray:
        """Return normalized anomaly scores in [0, 1] (higher = more anomalous)."""
        if self.pipeline is None:
            raise RuntimeError("AnomalyModel must be fitted before scoring")
        if df.empty:
            return np.array([], dtype=float)
        x = df[list(self.feature_columns)].to_numpy(dtype=float)
        raw = -self.pipeline.decision_function(x)
        norm = (raw - self.score_min) / (self.score_max - self.score_min)
        result: np.ndarray = np.clip(norm, 0.0, 1.0)
        return result

    def predict(self, df: pd.DataFrame, *, threshold: float | None = None) -> np.ndarray:
        """Return boolean anomaly flags using the configured threshold."""
        thr = self.threshold if threshold is None else threshold
        return self.score(df) >= thr

    def to_payload(self) -> dict[str, Any]:
        return {
            "contamination": self.contamination,
            "n_estimators": self.n_estimators,
            "random_state": self.random_state,
            "feature_columns": list(self.feature_columns),
            "threshold": self.threshold,
            "score_min": self.score_min,
            "score_max": self.score_max,
            "pipeline": self.pipeline,
            "model_version": self.model_version,
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self.to_payload(), path)

    @classmethod
    def load(cls, path: Path) -> AnomalyModel:
        data: dict[str, Any] = joblib.load(path)
        return cls(
            contamination=data["contamination"],
            n_estimators=int(data["n_estimators"]),
            random_state=int(data["random_state"]),
            feature_columns=tuple(data["feature_columns"]),
            threshold=float(data["threshold"]),
            score_min=float(data["score_min"]),
            score_max=float(data["score_max"]),
            pipeline=data["pipeline"],
            model_version=str(data["model_version"]),
        )
