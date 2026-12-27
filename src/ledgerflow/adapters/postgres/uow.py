"""SqlAlchemyUnitOfWork binding all repositories to a single transactional session."""

from __future__ import annotations

from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ledgerflow.adapters.postgres.dlq_repo import PostgresDLQRepo
from ledgerflow.adapters.postgres.event_repo import PostgresEventRepo
from ledgerflow.adapters.postgres.ledger_repo import PostgresLedgerRepo
from ledgerflow.adapters.postgres.recon_repo import PostgresReconRepo
from ledgerflow.adapters.postgres.stats_repo import PostgresStatsRepo
from ledgerflow.ports.repositories import DLQRepo, EventRepo, LedgerRepo, ReconRepo, StatsRepo


class SqlAlchemyUnitOfWork:
    """Async context manager providing transactional repository access."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._committed = False
        self.events: EventRepo
        self.ledger: LedgerRepo
        self.dlq: DLQRepo
        self.recon: ReconRepo
        self.stats: StatsRepo

    async def __aenter__(self) -> Self:
        session = self._session_factory()
        self._session = session
        self._committed = False
        self.events = PostgresEventRepo(session)
        self.ledger = PostgresLedgerRepo(session)
        self.dlq = PostgresDLQRepo(session)
        self.recon = PostgresReconRepo(session)
        self.stats = PostgresStatsRepo(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        assert self._session is not None
        try:
            if exc_type is not None or not self._committed:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None

    async def commit(self) -> None:
        assert self._session is not None
        await self._session.commit()
        self._committed = True

    async def rollback(self) -> None:
        assert self._session is not None
        await self._session.rollback()
        self._committed = False
