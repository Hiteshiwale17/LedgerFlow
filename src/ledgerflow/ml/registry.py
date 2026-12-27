"""Content-addressed model registry storing joblib artifacts + metadata JSON."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sklearn

from ledgerflow.ml.anomaly_model import AnomalyModel
from ledgerflow.ml.features import FEATURE_COLUMNS


class ModelRegistry:
    """Filesystem model registry keyed by artifact SHA-256 prefix."""

    def __init__(self, models_dir: str | Path = "data/models") -> None:
        self.models_dir = Path(models_dir)
        self.latest_pointer = self.models_dir / "latest.json"

    def save_model(
        self,
        model: AnomalyModel,
        *,
        metrics: dict[str, Any] | None = None,
        training_window: dict[str, str] | None = None,
    ) -> tuple[str, Path]:
        """Persist model artifact named by content SHA-256 prefix and update latest pointer."""
        self.models_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.models_dir / "_tmp_model.joblib"
        model.save(tmp_path)
        digest = hashlib.sha256(tmp_path.read_bytes()).hexdigest()[:12]
        version = f"iforest-{digest}"
        model.model_version = version

        artifact_path = self.models_dir / f"{digest}.joblib"
        tmp_path.replace(artifact_path)

        meta = {
            "model_version": version,
            "sha256_prefix": digest,
            "artifact_file": artifact_path.name,
            "features": list(model.feature_columns),
            "threshold": model.threshold,
            "metrics": metrics or {},
            "training_window": training_window or {},
            "sklearn_version": sklearn.__version__,
            "saved_at": datetime.now(UTC).isoformat(),
        }
        meta_path = self.models_dir / f"{digest}.meta.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        self.latest_pointer.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return version, artifact_path

    def load_latest_metadata(self) -> dict[str, Any] | None:
        if not self.latest_pointer.exists():
            return None
        data: dict[str, Any] = json.loads(self.latest_pointer.read_text(encoding="utf-8"))
        return data

    def load_latest(
        self,
        *,
        expected_features: tuple[str, ...] = FEATURE_COLUMNS,
    ) -> tuple[AnomalyModel, dict[str, Any]] | None:
        """Load the latest model artifact, refusing mismatched feature schemas."""
        meta = self.load_latest_metadata()
        if meta is None:
            return None
        artifact_path = self.models_dir / str(meta["artifact_file"])
        if not artifact_path.exists():
            return None
        model = AnomalyModel.load(artifact_path)
        if tuple(model.feature_columns) != tuple(expected_features):
            raise ValueError(
                f"Model feature schema mismatch: {model.feature_columns} != {expected_features}"
            )
        model.model_version = str(meta["model_version"])
        return model, meta
