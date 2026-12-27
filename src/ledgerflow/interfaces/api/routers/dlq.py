"""Dead-letter queue listing and replay endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from ledgerflow.container import Container
from ledgerflow.domain.enums import ReplayResult
from ledgerflow.interfaces.api.deps import get_container, require_admin_key
from ledgerflow.interfaces.api.schemas import DLQReplayRequest

router = APIRouter(prefix="/v1/dlq", tags=["dlq"])


@router.get("")
async def list_dlq(
    replay_result: ReplayResult | None = Query(default=None),
    only_unreplayed: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    async with container.uow() as uow:
        rows = await uow.dlq.list_dlq(
            replay_result=replay_result,
            only_unreplayed=only_unreplayed,
            limit=limit,
            offset=offset,
        )
        total = await uow.dlq.count()
    return {
        "total": total,
        "items": [
            {
                "id": r.id,
                "event_id": str(r.event_id),
                "error": r.error,
                "attempts": r.attempts,
                "failed_at": r.failed_at.isoformat(),
                "replayed_at": r.replayed_at.isoformat() if r.replayed_at else None,
                "replay_result": r.replay_result.value if r.replay_result else None,
                "replay_count": r.replay_count,
            }
            for r in rows
        ],
    }


@router.post("/replay", dependencies=[Depends(require_admin_key)])
async def replay_dlq(
    body: DLQReplayRequest,
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    ids = [UUID(x) for x in body.event_ids] if body.event_ids else None
    replayed = await container.replay_dlq.execute(
        event_ids=ids,
        replay_all=body.replay_all,
        limit=body.limit,
    )
    return {
        "replayed_count": len(replayed),
        "event_ids": [str(eid) for eid in replayed],
    }
