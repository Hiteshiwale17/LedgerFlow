"""UnitOfWork protocol ensuring atomic DB writes across repositories."""

from __future__ import annotations

from types import TracebackType
from typing import Protocol, Self

from ledgerflow.ports.repositories import DLQRepo, EventRepo, LedgerRepo, ReconRepo, StatsRepo


class UnitOfWork(Protocol):
    """Async transactional boundary exposing all repositories."""

    events: EventRepo
    ledger: LedgerRepo
    dlq: DLQRepo
    recon: ReconRepo
    stats: StatsRepo

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
