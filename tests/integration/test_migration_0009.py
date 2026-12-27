"""Integration test proving migration 0009 deduplicates dead_letter_events safely."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine


def _run_alembic(db_url: str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"db_url={db_url}", *args],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.integration
async def test_migration_0009_deduplicates_dlq_and_sets_replay_count(
    pg_engine: AsyncEngine,
) -> None:
    db_url = os.environ["TEST_DATABASE_URL"]
    env = dict(os.environ, DATABASE_URL=db_url)
    event_id = uuid4()
    t1 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    t2 = t1 + timedelta(minutes=5)
    t3 = t1 + timedelta(minutes=10)

    # Downgrade to 0008 where duplicates were allowed
    res_down = await asyncio.to_thread(_run_alembic, db_url, env, "downgrade", "0008")
    assert res_down.returncode == 0, res_down.stderr

    try:
        async with pg_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO events (
                        id, idempotency_key, event_type, payer_account, payee_account,
                        amount_minor, status
                    )
                    VALUES (:id, :k, 'PAYMENT', 'blocked.user@okaxis', 'm@okaxis', 5000, 'DLQ')
                    """
                ),
                {"id": event_id, "k": f"mig0009-{uuid4().hex[:8]}"},
            )
            # Insert 3 duplicate rows for the same event_id
            await conn.execute(
                text(
                    """
                    INSERT INTO dead_letter_events (event_id, error, attempts, failed_at)
                    VALUES
                        (:eid, 'first failure', 1, :t1),
                        (:eid, 'second failure', 1, :t2),
                        (:eid, 'latest failure', 1, :t3)
                    """
                ),
                {"eid": event_id, "t1": t1, "t2": t2, "t3": t3},
            )
    finally:
        # Always upgrade back to 0009 so later tests see head schema
        res_up = await asyncio.to_thread(_run_alembic, db_url, env, "upgrade", "0009")
        assert res_up.returncode == 0, res_up.stderr

    async with pg_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT error, replay_count, failed_at "
                    "FROM dead_letter_events WHERE event_id = :eid"
                ),
                {"eid": event_id},
            )
        ).all()
    assert len(rows) == 1
    assert rows[0].error == "latest failure"
    assert int(rows[0].replay_count) == 2

    # UNIQUE(event_id) now blocks duplicate rows at the DB level
    with pytest.raises(IntegrityError):
        async with pg_engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO dead_letter_events (event_id, error, attempts, failed_at)
                    VALUES (:eid, 'dup attempt', 1, :t3)
                    """
                ),
                {"eid": event_id, "t3": t3},
            )
