"""PSI data drift monitoring use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from ledgerflow.domain.models import DriftReportRecord
from ledgerflow.ml.psi import MIN_DRIFT_SAMPLES, compute_psi
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork

FEATURE_MIN_SAMPLES: dict[str, int] = {
    "amount_minor": MIN_DRIFT_SAMPLES,
    "hour_of_day": MIN_DRIFT_SAMPLES,
    "events_per_minute": 10,
}


class CheckDrift:
    """Computes PSI across baseline vs current windows for key event features."""

    def __init__(self, uow_factory: Callable[[], UnitOfWork], clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, *, window_minutes: int = 720) -> list[dict[str, Any]]:
        now = self._clock.now()
        current_end = now
        current_start = now - timedelta(minutes=window_minutes)
        baseline_end = current_start
        baseline_start = baseline_end - timedelta(minutes=window_minutes)

        async with self._uow_factory() as uow:
            values_map = await uow.stats.get_drift_feature_values(
                baseline_start=baseline_start,
                baseline_end=baseline_end,
                current_start=current_start,
                current_end=current_end,
            )

            reports: list[dict[str, Any]] = []
            for feature, (baseline_vals, current_vals) in values_map.items():
                min_n = FEATURE_MIN_SAMPLES.get(feature, MIN_DRIFT_SAMPLES)
                psi_res = compute_psi(
                    baseline_vals,
                    current_vals,
                    num_bins=10,
                    min_samples=min_n,
                )
                rec = DriftReportRecord(
                    id=0,
                    feature=feature,
                    psi=psi_res.psi,
                    status=psi_res.status,
                    window_start=current_start,
                    window_end=current_end,
                    created_at=now,
                    baseline_hist=psi_res.baseline_hist,
                    current_hist=psi_res.current_hist,
                    bin_edges=psi_res.bin_edges,
                )
                saved = await uow.stats.insert_drift_report(rec)
                reports.append(
                    {
                        "id": saved.id,
                        "feature": saved.feature,
                        "psi": saved.psi,
                        "status": saved.status.value,
                        "window_start": saved.window_start.isoformat(),
                        "window_end": saved.window_end.isoformat(),
                        "created_at": saved.created_at.isoformat(),
                        "baseline_hist": saved.baseline_hist,
                        "current_hist": saved.current_hist,
                        "bin_edges": saved.bin_edges,
                        "baseline_count": len(baseline_vals),
                        "current_count": len(current_vals),
                        "min_samples": min_n,
                    }
                )
            await uow.commit()

        return reports

    async def history(self, limit: int = 120) -> dict[str, Any]:
        async with self._uow_factory() as uow:
            rows = await uow.stats.list_drift_reports(limit=limit)

        latest_by_feature: dict[str, dict[str, Any]] = {}
        items: list[dict[str, Any]] = []
        for r in rows:
            item = {
                "id": r.id,
                "feature": r.feature,
                "psi": round(r.psi, 4) if r.psi is not None else None,
                "status": r.status.value,
                "window_start": r.window_start.isoformat(),
                "window_end": r.window_end.isoformat(),
                "created_at": r.created_at.isoformat(),
                "baseline_hist": r.baseline_hist,
                "current_hist": r.current_hist,
                "bin_edges": r.bin_edges,
            }
            items.append(item)
            if r.feature not in latest_by_feature:
                latest_by_feature[r.feature] = item

        return {
            "latest": list(latest_by_feature.values()),
            "history": list(reversed(items)),
        }
