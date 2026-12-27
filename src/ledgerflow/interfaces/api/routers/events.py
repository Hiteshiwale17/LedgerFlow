"""Events ingestion and inspection endpoints."""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from ledgerflow.application.ingest_event import CreatedOutcome, IngestRequest, ReplayOutcome
from ledgerflow.container import Container
from ledgerflow.domain.enums import EventStatus, EventType
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.errors import error_response
from ledgerflow.interfaces.api.schemas import EventCreateRequest, EventIngestResponse

router = APIRouter(prefix="/v1/events", tags=["events"])


def _encode_cursor(received_at: datetime, event_id: UUID) -> str:
    raw = f"{received_at.isoformat()}|{event_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID] | None:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_str, id_str = raw.split("|", 1)
        return datetime.fromisoformat(ts_str), UUID(id_str)
    except Exception:
        return None


def _serialize_event(ev: Any) -> dict[str, Any]:
    latency_ms = None
    if ev.processed_at is not None:
        latency_ms = round((ev.processed_at - ev.received_at).total_seconds() * 1000.0, 2)
    return {
        "id": str(ev.id),
        "idempotency_key": ev.idempotency_key,
        "event_type": ev.event_type.value,
        "payer_account": ev.payer_account,
        "payee_account": ev.payee_account,
        "amount_minor": ev.amount_minor,
        "currency": ev.currency,
        "payload": ev.payload,
        "status": ev.status.value,
        "attempts": ev.attempts,
        "next_attempt_at": ev.next_attempt_at.isoformat(),
        "last_error": ev.last_error,
        "locked_by": ev.locked_by,
        "locked_until": ev.locked_until.isoformat() if ev.locked_until else None,
        "version": ev.version,
        "received_at": ev.received_at.isoformat(),
        "processed_at": ev.processed_at.isoformat() if ev.processed_at else None,
        "latency_ms": latency_ms,
    }


@router.post(
    "",
    response_model=EventIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_admin_key)],
)
async def ingest_event(
    body: EventCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    container: Container = Depends(get_container),
) -> Any:
    """Idempotently ingest a UPI-style payment event."""
    if not idempotency_key or not idempotency_key.strip():
        return error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "MISSING_IDEMPOTENCY_KEY",
            "Header 'Idempotency-Key' is required",
        )

    outcome = await container.ingest.execute(
        IngestRequest(
            idempotency_key=idempotency_key.strip(),
            event_type=body.event_type,
            payer_account=body.payer_account,
            payee_account=body.payee_account,
            amount_minor=body.amount_minor,
            currency=body.currency,
            payload=body.payload,
        )
    )
    if isinstance(outcome, CreatedOutcome):
        response.status_code = status.HTTP_202_ACCEPTED
        return outcome.response
    assert isinstance(outcome, ReplayOutcome)
    response.status_code = status.HTTP_200_OK
    response.headers["Idempotent-Replay"] = "true"
    return outcome.response


@router.get("")
async def list_events(
    event_status: EventStatus | None = Query(default=None, alias="status"),
    event_type: EventType | None = Query(default=None),
    account: str | None = Query(default=None),
    search: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """List events with filtering and keyset cursor pagination."""
    cursor_ts: datetime | None = None
    cursor_id: UUID | None = None
    if cursor:
        decoded = _decode_cursor(cursor)
        if decoded is None:
            return error_response(  # type: ignore[return-value]
                status.HTTP_400_BAD_REQUEST,
                "INVALID_CURSOR",
                "Cursor token is malformed",
            )
        cursor_ts, cursor_id = decoded

    async with container.uow() as uow:
        rows = await uow.events.list_events(
            status=event_status,
            event_type=event_type,
            account=account,
            search=search,
            date_from=date_from,
            date_to=date_to,
            cursor_received_at=cursor_ts,
            cursor_id=cursor_id,
            limit=limit + 1,
        )

    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = _encode_cursor(page[-1].received_at, page[-1].id) if has_more and page else None
    return {
        "items": [_serialize_event(ev) for ev in page],
        "next_cursor": next_cursor,
        "has_more": has_more,
    }


@router.get("/{event_id}")
async def get_event_detail(
    event_id: UUID,
    container: Container = Depends(get_container),
) -> Any:
    """Return event details, full state transition timeline, and ledger entries."""
    async with container.uow() as uow:
        ev = await uow.events.get(event_id)
        if ev is None:
            return error_response(
                status.HTTP_404_NOT_FOUND,
                "EVENT_NOT_FOUND",
                f"Event {event_id} not found",
            )
        transitions = await uow.events.list_transitions(event_id)
        ledger = await uow.ledger.list_for_event(event_id)

    return {
        "event": _serialize_event(ev),
        "transitions": [
            {
                "id": t.id,
                "from_status": t.from_status.value if t.from_status else None,
                "to_status": t.to_status.value,
                "reason": t.reason,
                "worker_id": t.worker_id,
                "at": t.at.isoformat(),
            }
            for t in transitions
        ],
        "ledger_entries": [
            {
                "id": le.id,
                "account": le.account,
                "direction": le.direction.value,
                "amount_minor": le.amount_minor,
                "currency": le.currency,
                "created_at": le.created_at.isoformat(),
            }
            for le in ledger
        ],
    }
