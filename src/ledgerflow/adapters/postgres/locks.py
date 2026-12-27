"""PostgreSQL session-level advisory lock context manager."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ledgerflow.domain.errors import AlreadyRunningError

RECON_LOCK_KEY = 884210001


@asynccontextmanager
async def advisory_lock(
    conn: AsyncConnection,
    lock_key: int = RECON_LOCK_KEY,
) -> AsyncIterator[None]:
    """Acquire a non-blocking PostgreSQL advisory lock or raise AlreadyRunningError."""
    result = await conn.execute(
        text("SELECT pg_try_advisory_lock(:key)"),
        {"key": lock_key},
    )
    acquired = bool(result.scalar_one())
    if not acquired:
        raise AlreadyRunningError()
    try:
        yield
    finally:
        await conn.execute(
            text("SELECT pg_advisory_unlock(:key)"),
            {"key": lock_key},
        )
