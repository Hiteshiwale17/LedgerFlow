"""Streaming settlement CSV reader with constant memory and incremental SHA-256."""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import AsyncIterator, Iterable
from datetime import UTC, datetime
from pathlib import Path

from ledgerflow.domain.models import SettlementRow
from ledgerflow.ports.settlement_source import BadSettlementRow

REQUIRED_COLUMNS = ("external_ref", "amount_minor", "settled_at")
MAX_REPORTED_BAD_ROWS = 50


def _parse_iso_datetime(raw: str) -> datetime:
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def compute_sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class CsvSettlementSource:
    """Streams settlement CSV rows from disk while validating and tracking bad rows."""

    def __init__(self, path: Path, source_name: str | None = None) -> None:
        self.path = path
        self.source_name = source_name or path.name
        self.file_sha256 = compute_sha256_file(path)
        self.bad_rows: list[BadSettlementRow] = []

    async def stream_rows(self) -> AsyncIterator[SettlementRow]:
        """Yield validated SettlementRow objects with constant memory usage."""
        self.bad_rows = []
        with self.path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError("Settlement CSV is empty or missing header row")
            missing = [col for col in REQUIRED_COLUMNS if col not in reader.fieldnames]
            if missing:
                raise ValueError(f"Settlement CSV missing required columns: {', '.join(missing)}")

            for line_num, raw_row in enumerate(reader, start=2):
                parsed = _parse_row(line_num, raw_row, self.bad_rows)
                if parsed is not None:
                    yield parsed


class InMemoryCsvSettlementSource:
    """Streams settlement rows from raw bytes (e.g., multipart HTTP upload)."""

    def __init__(self, data: bytes, source_name: str = "upload.csv") -> None:
        self._data = data
        self.source_name = source_name
        self.file_sha256 = hashlib.sha256(data).hexdigest()
        self.bad_rows: list[BadSettlementRow] = []

    async def stream_rows(self) -> AsyncIterator[SettlementRow]:
        self.bad_rows = []
        text_stream = io.TextIOWrapper(io.BytesIO(self._data), encoding="utf-8", newline="")
        reader = csv.DictReader(text_stream)
        if not reader.fieldnames:
            raise ValueError("Settlement CSV is empty or missing header row")
        missing = [col for col in REQUIRED_COLUMNS if col not in reader.fieldnames]
        if missing:
            raise ValueError(f"Settlement CSV missing required columns: {', '.join(missing)}")

        for line_num, raw_row in enumerate(reader, start=2):
            parsed = _parse_row(line_num, raw_row, self.bad_rows)
            if parsed is not None:
                yield parsed


def _parse_row(
    line_num: int,
    raw_row: dict[str | None, str | None],
    bad_rows: list[BadSettlementRow],
) -> SettlementRow | None:
    ext_ref = (raw_row.get("external_ref") or "").strip()
    amount_raw = (raw_row.get("amount_minor") or "").strip()
    settled_raw = (raw_row.get("settled_at") or "").strip()
    if not ext_ref:
        _record_bad(bad_rows, line_num, "missing external_ref", str(raw_row))
        return None
    if "." in amount_raw:
        _record_bad(bad_rows, line_num, "amount_minor must be integer paise", amount_raw)
        return None
    try:
        amount_minor = int(amount_raw)
    except ValueError:
        _record_bad(bad_rows, line_num, "invalid integer amount_minor", amount_raw)
        return None
    if amount_minor <= 0:
        _record_bad(bad_rows, line_num, "amount_minor must be > 0", amount_raw)
        return None
    try:
        settled_at = _parse_iso_datetime(settled_raw)
    except ValueError:
        _record_bad(bad_rows, line_num, "invalid ISO timestamp settled_at", settled_raw)
        return None
    return SettlementRow(
        external_ref=ext_ref,
        amount_minor=amount_minor,
        settled_at=settled_at,
    )


def _record_bad(bad_rows: list[BadSettlementRow], line_num: int, reason: str, raw: str) -> None:
    if len(bad_rows) < MAX_REPORTED_BAD_ROWS:
        bad_rows.append(BadSettlementRow(line_number=line_num, reason=reason, raw=raw[:200]))


def rows_to_csv_bytes(rows: Iterable[SettlementRow]) -> bytes:
    """Serialize SettlementRow iterable to UTF-8 CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(REQUIRED_COLUMNS)
    for r in rows:
        writer.writerow([r.external_ref, r.amount_minor, r.settled_at.isoformat()])
    return buf.getvalue().encode("utf-8")
