"""PostgreSQL LedgerRepo adapter (append-only double-entry ledger)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from ledgerflow.adapters.postgres.tables import ledger_entries_table
from ledgerflow.domain.enums import Direction
from ledgerflow.domain.models import LedgerEntry


def _row_to_entry(row: Any) -> LedgerEntry:
    return LedgerEntry(
        id=int(row.id),
        event_id=row.event_id,
        account=row.account,
        direction=Direction(row.direction),
        amount_minor=int(row.amount_minor),
        currency=row.currency,
        created_at=row.created_at,
    )


class PostgresLedgerRepo:
    """Async PostgreSQL implementation of LedgerRepo."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def post_entries(
        self,
        *,
        event_id: UUID,
        payer_account: str,
        payee_account: str,
        amount_minor: int,
        currency: str,
        created_at: datetime,
    ) -> tuple[LedgerEntry, LedgerEntry]:
        rows = (
            await self._session.execute(
                insert(ledger_entries_table)
                .values(
                    [
                        {
                            "event_id": event_id,
                            "account": payer_account,
                            "direction": Direction.DEBIT.value,
                            "amount_minor": amount_minor,
                            "currency": currency,
                            "created_at": created_at,
                        },
                        {
                            "event_id": event_id,
                            "account": payee_account,
                            "direction": Direction.CREDIT.value,
                            "amount_minor": amount_minor,
                            "currency": currency,
                            "created_at": created_at,
                        },
                    ]
                )
                .returning(*ledger_entries_table.c)
            )
        ).all()
        entries = [_row_to_entry(r) for r in rows]
        debit = next(e for e in entries if e.direction == Direction.DEBIT)
        credit = next(e for e in entries if e.direction == Direction.CREDIT)
        return debit, credit

    async def list_for_event(self, event_id: UUID) -> list[LedgerEntry]:
        rows = (
            await self._session.execute(
                select(ledger_entries_table)
                .where(ledger_entries_table.c.event_id == event_id)
                .order_by(ledger_entries_table.c.id.asc())
            )
        ).all()
        return [_row_to_entry(r) for r in rows]

    async def sum_by_direction(self) -> dict[Direction, int]:
        rows = (
            await self._session.execute(
                select(
                    ledger_entries_table.c.direction,
                    func.coalesce(func.sum(ledger_entries_table.c.amount_minor), 0),
                ).group_by(ledger_entries_table.c.direction)
            )
        ).all()
        out: dict[Direction, int] = {Direction.DEBIT: 0, Direction.CREDIT: 0}
        for direction_val, total in rows:
            out[Direction(direction_val)] = int(total)
        return out
