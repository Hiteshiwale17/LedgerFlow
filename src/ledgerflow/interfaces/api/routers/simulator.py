"""Built-in traffic simulator and settlement CSV generator endpoints."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text

from ledgerflow.adapters.settlement_csv import InMemoryCsvSettlementSource, rows_to_csv_bytes
from ledgerflow.application.simulator import SimulatorConfig
from ledgerflow.container import Container
from ledgerflow.generator.settlement import LedgerItem, generate_settlement_rows
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.schemas import SettlementGenerateRequest, SimulatorStartRequest

router = APIRouter(prefix="/v1/simulator", tags=["simulator"])


@router.get("/status")
async def simulator_status(container: Container = Depends(get_container)) -> dict[str, Any]:
    return container.simulator.status()


@router.post("/start", dependencies=[Depends(require_admin_key)])
async def start_simulator(
    body: SimulatorStartRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    return await container.simulator.start(
        SimulatorConfig(
            rate=body.rate,
            duration_seconds=body.duration_seconds,
            duplicate_rate=body.duplicate_rate,
            bad_data_rate=body.bad_data_rate,
            retryable_failure_rate=body.retryable_failure_rate,
            permanent_failure_rate=body.permanent_failure_rate,
            burst_mode=body.burst_mode,
            anomaly_rate=body.anomaly_rate,
            drift_shift=body.drift_shift,
            seed=body.seed,
            scenario=body.scenario,
        )
    )


@router.post("/pause", dependencies=[Depends(require_admin_key)])
async def pause_simulator(container: Container = Depends(get_container)) -> dict[str, Any]:
    return await container.simulator.pause()


@router.post("/stop", dependencies=[Depends(require_admin_key)])
async def stop_simulator(container: Container = Depends(get_container)) -> dict[str, Any]:
    return await container.simulator.stop()


@router.post("/settlement", dependencies=[Depends(require_admin_key)])
async def generate_settlement(
    body: SettlementGenerateRequest = SettlementGenerateRequest(),
    container: Container = Depends(get_container),
) -> Any:
    """Generate a settlement CSV matching current ledger with controlled mismatches."""
    async with container.engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT e.idempotency_key, le.amount_minor, le.created_at AS posted_at
                    FROM ledger_entries le
                    JOIN events e ON e.id = le.event_id
                    WHERE le.direction = 'DEBIT'
                    ORDER BY le.created_at DESC
                    LIMIT 5000
                    """
                )
            )
        ).all()

    ledger_items = [
        LedgerItem(
            idempotency_key=r.idempotency_key,
            amount_minor=int(r.amount_minor),
            posted_at=r.posted_at,
        )
        for r in rows
    ]
    generated = generate_settlement_rows(
        ledger_items,
        seed=body.seed,
        missing_in_settlement_rate=body.missing_in_settlement_rate,
        amount_diff_rate=body.amount_diff_rate,
        missing_in_ledger_count=body.missing_in_ledger_count,
        anomaly_amount_tamper_rate=body.anomaly_amount_tamper_rate,
    )
    csv_bytes = rows_to_csv_bytes(generated.rows)
    filename = body.source_name or f"settlement-{uuid4().hex[:8]}.csv"

    if body.run_reconciliation:
        source = InMemoryCsvSettlementSource(csv_bytes, source_name=filename)
        run, bad_rows = await container.reconcile.execute(
            source,
            as_of=container.clock.now(),
            tolerance_hours=0,
        )
        return {
            "source_name": filename,
            "rows_generated": len(generated.rows),
            "run_id": str(run.id),
            "total_matched": run.total_matched,
            "total_mismatch": run.total_mismatch,
            "bad_rows_count": len(bad_rows),
        }

    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
