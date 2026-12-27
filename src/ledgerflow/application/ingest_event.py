"""Idempotent event ingestion use case (pure orchestration over ports)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from ledgerflow.domain.enums import EventType
from ledgerflow.domain.errors import ConflictError, OverloadError
from ledgerflow.domain.models import NewEvent, validate_upi_account
from ledgerflow.observability.metrics import counters
from ledgerflow.ports.clock import Clock
from ledgerflow.ports.unit_of_work import UnitOfWork


@dataclass(frozen=True, slots=True)
class IngestRequest:
    """Validated command passed to IngestEvent."""

    idempotency_key: str
    event_type: EventType
    payer_account: str
    payee_account: str
    amount_minor: int
    currency: str = "INR"
    payload: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class CreatedOutcome:
    event_id: UUID
    response: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ReplayOutcome:
    event_id: UUID
    response: dict[str, Any]


IngestOutcome = CreatedOutcome | ReplayOutcome


def canonical_request_hash(req: IngestRequest) -> str:
    """Compute deterministic SHA-256 hash over canonical JSON request fields."""
    canonical = json.dumps(
        {
            "event_type": req.event_type.value,
            "payer_account": req.payer_account,
            "payee_account": req.payee_account,
            "amount_minor": req.amount_minor,
            "currency": req.currency,
            "payload": req.payload or {},
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class IngestEvent:
    """Handles load shedding, canonical hashing, and atomic idempotent insertion."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        *,
        high_watermark: int = 10000,
        idempotency_ttl_hours: int = 24,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._high_watermark = high_watermark
        self._ttl_hours = idempotency_ttl_hours

    async def execute(self, req: IngestRequest) -> IngestOutcome:
        if isinstance(req.amount_minor, bool) or not isinstance(req.amount_minor, int):
            raise ValueError("amount_minor must be an integer in paise")
        if req.amount_minor <= 0:
            raise ValueError("amount_minor must be > 0")
        if not validate_upi_account(req.payer_account):
            raise ValueError(f"Invalid payer UPI account: {req.payer_account}")
        if not validate_upi_account(req.payee_account):
            raise ValueError(f"Invalid payee UPI account: {req.payee_account}")

        req_hash = canonical_request_hash(req)
        now = self._clock.now()
        new_event = NewEvent(
            id=uuid4(),
            idempotency_key=req.idempotency_key,
            event_type=req.event_type,
            payer_account=req.payer_account,
            payee_account=req.payee_account,
            amount_minor=req.amount_minor,
            currency=req.currency,
            payload=dict(req.payload or {}),
            request_hash=req_hash,
            received_at=now,
            expires_at=now + timedelta(hours=self._ttl_hours),
        )

        async with self._uow_factory() as uow:
            pending = await uow.events.count_pending()
            if pending >= self._high_watermark:
                counters.inc_load_shed()
                raise OverloadError(retry_after=5)

            result = await uow.events.insert_if_absent(new_event)
            await uow.commit()

        if result.outcome == "created":
            counters.inc_ingested()
            return CreatedOutcome(event_id=result.event_id, response=result.stored_response)
        if result.outcome == "duplicate_same":
            counters.inc_duplicate()
            return ReplayOutcome(event_id=result.event_id, response=result.stored_response)
        counters.inc_conflict()
        raise ConflictError(
            f"Idempotency key '{req.idempotency_key}' already used with a different request payload"
        )
