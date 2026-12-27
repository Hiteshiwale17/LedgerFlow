"""PSI drift check and history endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from ledgerflow.container import Container
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.schemas import DriftCheckRequest

router = APIRouter(prefix="/v1/drift", tags=["drift"])


@router.post("/check", dependencies=[Depends(require_admin_key)])
async def run_drift_check(
    body: DriftCheckRequest = DriftCheckRequest(),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    reports = await container.check_drift.execute(window_minutes=body.window_minutes)
    return {"reports": reports}


@router.get("")
async def get_drift_history(
    limit: int = Query(default=120, ge=1, le=500),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return await container.check_drift.history(limit=limit)
