"""Settlement CSV source protocol."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from ledgerflow.domain.models import SettlementRow


@dataclass(frozen=True, slots=True)
class BadSettlementRow:
    """Validation issue encountered while streaming a settlement CSV."""

    line_number: int
    reason: str
    raw: str


class SettlementSource(Protocol):
    """Streams settlement rows with constant memory while computing file SHA-256."""

    source_name: str
    file_sha256: str
    bad_rows: list[BadSettlementRow]

    def stream_rows(self) -> AsyncIterator[SettlementRow]:
        """Yield valid SettlementRow items one by one."""
        ...
