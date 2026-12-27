"""Health, readiness, Prometheus metrics, and system info endpoints."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text

from ledgerflow import __version__
from ledgerflow.container import Container
from ledgerflow.interfaces.api.deps import get_container
from ledgerflow.observability.metrics import render_prometheus_metrics

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe (always 200 if process is running)."""
    return {"status": "ok", "version": __version__}


@router.get("/ready")
async def ready(
    response: Response, container: Container = Depends(get_container)
) -> dict[str, Any]:
    """Readiness probe verifying PostgreSQL connectivity."""
    try:
        async with container.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": "unreachable", "error": type(exc).__name__}


@router.get("/metrics")
async def metrics() -> Response:
    """Prometheus exposition metrics."""
    return Response(content=render_prometheus_metrics(), media_type="text/plain; version=0.0.4")


@router.get("/v1/system")
async def system_info(container: Container = Depends(get_container)) -> dict[str, Any]:
    """Read-only configuration, worker heartbeats, and migration version for the System page."""
    s = container.settings
    now = container.clock.now()
    migration_version = "unknown"
    heartbeats_out: list[dict[str, Any]] = []

    try:
        async with container.engine.connect() as conn:
            rev = (
                await conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
            ).scalar_one_or_none()
            if rev:
                migration_version = str(rev)
    except Exception:
        pass

    async with container.uow() as uow:
        hbs = await uow.stats.list_heartbeats()
        alive_cutoff = now - timedelta(seconds=20)
        visible_cutoff = now - timedelta(minutes=10)
        for hb in hbs:
            if hb.last_seen < visible_cutoff:
                continue
            heartbeats_out.append(
                {
                    "worker_id": hb.worker_id,
                    "started_at": hb.started_at.isoformat(),
                    "last_seen": hb.last_seen.isoformat(),
                    "processed_count": hb.processed_count,
                    "pid": hb.pid,
                    "alive": hb.last_seen >= alive_cutoff,
                }
            )

    return {
        "version": __version__,
        "environment": s.environment,
        "migration_version": migration_version,
        "admin_key_required": bool(s.admin_key),
        "worker_embedded": s.worker_embedded,
        "config": {
            "db_pool_size": s.db_pool_size,
            "worker_concurrency": s.worker_concurrency,
            "queue_maxsize": s.queue_maxsize,
            "claim_batch_size": s.claim_batch_size,
            "lease_seconds": s.lease_seconds,
            "reaper_interval_seconds": s.reaper_interval_seconds,
            "max_attempts": s.max_attempts,
            "backoff_base_seconds": s.backoff_base_seconds,
            "backoff_cap_seconds": s.backoff_cap_seconds,
            "ingest_high_watermark": s.ingest_high_watermark,
            "recon_tolerance_hours": s.recon_tolerance_hours,
            "simulator_max_rate": s.simulator_max_rate,
            "simulator_max_seconds": s.simulator_max_seconds,
        },
        "workers": heartbeats_out,
    }
