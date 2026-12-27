"""FastAPI application factory with lifespan, routers, and static SPA serving."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ledgerflow import __version__
from ledgerflow.config import Settings, get_settings
from ledgerflow.container import Container, build_container
from ledgerflow.interfaces.api.errors import error_response, register_exception_handlers
from ledgerflow.interfaces.api.middleware import (
    CorrelationAndLoggingMiddleware,
    MaxBodySizeMiddleware,
    TokenBucketRateLimiter,
)
from ledgerflow.interfaces.api.routers import (
    anomalies,
    dlq,
    drift,
    events,
    health,
    reconciliation,
    simulator,
    stats,
    stream,
)
from ledgerflow.observability.logging import configure_logging, get_logger
from ledgerflow.workers.runner import WorkerRunner

logger = get_logger(__name__)

_SPA_EXCLUDED_PREFIXES = ("v1/", "health", "ready", "metrics", "docs", "redoc", "openapi.json")


def _find_web_dist() -> Path | None:
    candidates = [
        Path.cwd() / "web" / "dist",
        Path(__file__).resolve().parents[4] / "web" / "dist",
    ]
    for path in candidates:
        if path.is_dir() and (path / "index.html").is_file():
            return path
    return None


def create_app(
    settings: Settings | None = None,
    *,
    container_override: Container | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, log_format=cfg.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = container_override or build_container(cfg)
        app.state.container = container

        broadcaster = stream.StreamBroadcaster(container, interval_seconds=1.0)
        app.state.broadcaster = broadcaster
        broadcaster.start()

        embedded_runner: WorkerRunner | None = None
        embedded_task: asyncio.Task[None] | None = None
        if cfg.worker_embedded and container_override is None:
            embedded_runner = WorkerRunner(
                settings=cfg,
                uow_factory=container.uow,
                clock=container.clock,
            )
            embedded_task = asyncio.create_task(
                embedded_runner.run(install_signals=False),
                name="embedded-worker",
            )
            logger.info("embedded_worker_started", worker_id=embedded_runner.worker_id)

        try:
            yield
        finally:
            await broadcaster.stop()
            if embedded_runner is not None and embedded_task is not None:
                embedded_runner.request_shutdown()
                try:
                    await asyncio.wait_for(embedded_task, timeout=15.0)
                except TimeoutError:
                    embedded_task.cancel()
            if container_override is None:
                await container.close()

    docs_url = "/docs" if cfg.enable_docs else None
    redoc_url = "/redoc" if cfg.enable_docs else None
    openapi_url = "/openapi.json" if cfg.enable_docs else None

    app = FastAPI(
        title="LedgerFlow API",
        version=__version__,
        description=(
            "High-throughput UPI-style payment ingestion, double-entry ledger, "
            "reconciliation, and ML anomaly detection."
        ),
        lifespan=lifespan,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
    )
    if container_override is not None:
        app.state.container = container_override
        app.state.broadcaster = stream.StreamBroadcaster(container_override, interval_seconds=1.0)

    # Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID", "Idempotent-Replay", "Retry-After"],
    )
    app.add_middleware(MaxBodySizeMiddleware, max_bytes=1024 * 1024)
    app.add_middleware(TokenBucketRateLimiter, rate_per_second=cfg.rate_limit_per_second)
    app.add_middleware(CorrelationAndLoggingMiddleware)

    # Exception handlers
    register_exception_handlers(app)

    # Routers
    app.include_router(health.router)
    app.include_router(events.router)
    app.include_router(dlq.router)
    app.include_router(reconciliation.router)
    app.include_router(anomalies.router)
    app.include_router(drift.router)
    app.include_router(simulator.router)
    app.include_router(stats.router)
    app.include_router(stream.router)

    # Static frontend SPA serving (production single-container deploy)
    web_dist = _find_web_dist()
    if web_dist is not None:
        assets_dir = web_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> object:
            if any(full_path.startswith(p) for p in _SPA_EXCLUDED_PREFIXES):
                return error_response(404, "NOT_FOUND", f"Endpoint '/{full_path}' not found")
            candidate = (web_dist / full_path).resolve()
            if (
                full_path
                and str(candidate).startswith(str(web_dist.resolve()))
                and candidate.is_file()
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(web_dist / "index.html"))

    return app
