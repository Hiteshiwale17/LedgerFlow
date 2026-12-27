"""PostgreSQL schema constraint verification tests."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine


@pytest.mark.integration
async def test_duplicate_idempotency_key_rejected(pg_engine: AsyncEngine) -> None:
    key = f"dup-{uuid4().hex}"
    async with pg_engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO events (
                    id, idempotency_key, event_type, payer_account, payee_account, amount_minor
                )
                VALUES (:id, :k, 'PAYMENT', 'alice@okaxis', 'swiggy@okhdfcbank', 1000)
                """
            ),
            {"id": uuid4(), "k": key},
        )
    with pytest.raises(IntegrityError):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO events (
                        id, idempotency_key, event_type, payer_account, payee_account, amount_minor
                    )
                    VALUES (:id, :k, 'PAYMENT', 'alice@okaxis', 'swiggy@okhdfcbank', 1000)
                    """
                ),
                {"id": uuid4(), "k": key},
            )


@pytest.mark.integration
async def test_non_positive_amount_rejected(pg_engine: AsyncEngine) -> None:
    with pytest.raises(IntegrityError):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO events (
                        id, idempotency_key, event_type, payer_account, payee_account, amount_minor
                    )
                    VALUES (:id, :k, 'PAYMENT', 'alice@okaxis', 'swiggy@okhdfcbank', 0)
                    """
                ),
                {"id": uuid4(), "k": f"neg-{uuid4().hex}"},
            )


@pytest.mark.integration
async def test_ledger_unique_and_append_only_triggers(pg_engine: AsyncEngine) -> None:
    ev_id = uuid4()
    async with pg_engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO events (
                    id, idempotency_key, event_type, payer_account,
                    payee_account, amount_minor, status
                )
                VALUES (:id, :k, 'PAYMENT', 'alice@okaxis', 'swiggy@okhdfcbank', 5000, 'POSTED')
                """
            ),
            {"id": ev_id, "k": f"led-{uuid4().hex}"},
        )
        await conn.execute(
            text(
                """
                INSERT INTO ledger_entries (
                    event_id, account, direction, amount_minor, currency, created_at
                )
                VALUES (:eid, 'alice@okaxis', 'DEBIT', 5000, 'INR', :now)
                """
            ),
            {"eid": ev_id, "now": datetime.now(UTC)},
        )

    # Duplicate (event_id, direction) blocked
    with pytest.raises(IntegrityError):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO ledger_entries (
                        event_id, account, direction, amount_minor, currency
                    )
                    VALUES (:eid, 'alice@okaxis', 'DEBIT', 5000, 'INR')
                    """
                ),
                {"eid": ev_id},
            )

    # UPDATE blocked by trigger
    with pytest.raises(DBAPIError, match="append-only"):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text("UPDATE ledger_entries SET amount_minor = 1 WHERE event_id = :eid"),
                {"eid": ev_id},
            )

    # DELETE blocked by trigger
    with pytest.raises(DBAPIError, match="append-only"):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM ledger_entries WHERE event_id = :eid"),
                {"eid": ev_id},
            )

    # TRUNCATE blocked by statement trigger
    with pytest.raises(DBAPIError, match="append-only"):
        async with pg_engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE ledger_entries"))
