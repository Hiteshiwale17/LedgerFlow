"""Dashboard overview KPIs and timeseries endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from ledgerflow.container import Container
from ledgerflow.interfaces.api.deps import get_container

router = APIRouter(prefix="/v1/stats", tags=["stats"])


@router.get("/overview")
async def stats_overview(container: Container = Depends(get_container)) -> dict[str, Any]:
    return await container.stats.overview()


@router.get("/timeseries")
async def stats_timeseries(
    window: Literal["15m", "1h", "24h"] = Query(default="15m"),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    points = await container.stats.timeseries(window=window)
    return {"window": window, "points": points}
