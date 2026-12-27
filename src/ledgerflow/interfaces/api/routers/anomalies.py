"""ML anomaly scoring and inspection endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from ledgerflow.container import Container
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.schemas import AnomalyScoreRequest

router = APIRouter(prefix="/v1/anomalies", tags=["anomalies"])


@router.post("/score", dependencies=[Depends(require_admin_key)])
async def score_anomalies(
    body: AnomalyScoreRequest = AnomalyScoreRequest(),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return await container.score_anomalies.execute(retrain=body.retrain)


@router.get("")
async def get_anomalies(
    only_anomalies: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=500),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return await container.score_anomalies.get_summary(
        only_anomalies=only_anomalies,
        limit=limit,
    )
