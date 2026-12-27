"""Reconciliation upload, history, and mismatch endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile, status

from ledgerflow.adapters.settlement_csv import InMemoryCsvSettlementSource
from ledgerflow.application.reconcile import get_run_detail
from ledgerflow.container import Container
from ledgerflow.domain.enums import MismatchType
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.errors import error_response

router = APIRouter(prefix="/v1/reconciliation", tags=["reconciliation"])


@router.post("/runs", dependencies=[Depends(require_admin_key)])
async def upload_and_reconcile(
    file: UploadFile = File(...),
    as_of: datetime | None = Query(default=None),
    tolerance_hours: int | None = Query(default=None, ge=0, le=720),
    container: Container = Depends(get_container),
) -> Any:
    max_bytes = container.settings.max_csv_upload_bytes
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        return error_response(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "FILE_TOO_LARGE",
            f"Settlement CSV exceeds maximum upload size of {max_bytes} bytes",
        )
    source = InMemoryCsvSettlementSource(data, source_name=file.filename or "settlement.csv")
    run, bad_rows = await container.reconcile.execute(
        source,
        as_of=as_of,
        tolerance_hours=tolerance_hours,
    )
    return {
        "run": {
            "id": str(run.id),
            "source_name": run.source_name,
            "file_sha256": run.file_sha256,
            "as_of": run.as_of.isoformat(),
            "started_at": run.started_at.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "status": run.status.value,
            "total_matched": run.total_matched,
            "total_mismatch": run.total_mismatch,
        },
        "bad_rows_count": len(bad_rows),
        "bad_rows": [
            {"line_number": b.line_number, "reason": b.reason, "raw": b.raw} for b in bad_rows
        ],
    }


@router.get("/runs")
async def list_runs(
    limit: int = Query(default=50, ge=1, le=200),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    async with container.uow() as uow:
        runs = await uow.recon.list_runs(limit=limit)
    return {
        "items": [
            {
                "id": str(r.id),
                "source_name": r.source_name,
                "file_sha256": r.file_sha256,
                "as_of": r.as_of.isoformat(),
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "status": r.status.value,
                "total_matched": r.total_matched,
                "total_mismatch": r.total_mismatch,
            }
            for r in runs
        ]
    }


@router.get("/runs/{run_id}")
async def run_detail(
    run_id: UUID,
    container: Container = Depends(get_container),
) -> Any:
    detail = await get_run_detail(container.uow, run_id)
    if detail is None:
        return error_response(
            status.HTTP_404_NOT_FOUND,
            "RUN_NOT_FOUND",
            f"Reconciliation run {run_id} not found",
        )
    return detail


@router.get("/runs/{run_id}/mismatches")
async def run_mismatches(
    run_id: UUID,
    mismatch_type: MismatchType | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    async with container.uow() as uow:
        items = await uow.recon.list_mismatches(
            run_id=run_id,
            mismatch_type=mismatch_type,
            limit=limit,
            offset=offset,
        )
    return {
        "items": [
            {
                "id": m.id,
                "run_id": str(m.run_id),
                "event_id": str(m.event_id) if m.event_id else None,
                "external_ref": m.external_ref,
                "mismatch_type": m.mismatch_type.value,
                "ledger_amount": m.ledger_amount,
                "settled_amount": m.settled_amount,
                "detected_at": m.detected_at.isoformat(),
                "anomaly_score": round(m.anomaly_score, 4) if m.anomaly_score is not None else None,
                "is_anomaly": m.is_anomaly,
            }
            for m in items
        ]
    }
