"""Unit tests for PSI drift, IngestEvent with FakeUnitOfWork, and URL normalization."""

from __future__ import annotations

import pytest
from tests.conftest import FakeUnitOfWork

from ledgerflow.adapters.clock import FakeClock
from ledgerflow.application.ingest_event import (
    CreatedOutcome,
    IngestEvent,
    IngestRequest,
    ReplayOutcome,
)
from ledgerflow.config import normalize_database_url
from ledgerflow.domain.enums import DriftStatus, EventType
from ledgerflow.domain.errors import ConflictError, OverloadError
from ledgerflow.ml.psi import classify_psi, compute_psi


def test_normalize_database_url() -> None:
    assert (
        normalize_database_url("postgres://u:p@host:5432/db")
        == "postgresql+asyncpg://u:p@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql://u:p@host:5432/db")
        == "postgresql+asyncpg://u:p@host:5432/db"
    )
    assert (
        normalize_database_url("postgresql+asyncpg://u:p@host:5432/db")
        == "postgresql+asyncpg://u:p@host:5432/db"
    )


def test_psi_identical_zero_and_monotonic_shift() -> None:
    base = [float(i) for i in range(1, 201)]
    res_same = compute_psi(base, base)
    assert res_same.psi == pytest.approx(0.0, abs=1e-4)
    assert res_same.status == DriftStatus.STABLE

    small_shift = [x + 15.0 for x in base]
    large_shift = [x + 150.0 for x in base]
    psi_small = compute_psi(base, small_shift).psi
    psi_large = compute_psi(base, large_shift).psi
    assert psi_small is not None and psi_large is not None
    assert psi_large > psi_small > 0.0
    assert classify_psi(0.05) == DriftStatus.STABLE
    assert classify_psi(0.15) == DriftStatus.WARNING
    assert classify_psi(0.40) == DriftStatus.DRIFT


def test_psi_insufficient_data_returns_none() -> None:
    tiny = [1.0, 2.0, 3.0, 4.0, 5.0]
    res = compute_psi(tiny, tiny, min_samples=30)
    assert res.psi is None
    assert res.status == DriftStatus.INSUFFICIENT_DATA
    assert res.baseline_count == 5
    assert res.current_count == 5


async def test_ingest_event_unit_outcomes() -> None:
    store: dict[str, object] = {"events": {}, "idem": {}, "transitions": []}
    clock = FakeClock()
    use_case = IngestEvent(lambda: FakeUnitOfWork(store), clock, high_watermark=2)

    req1 = IngestRequest(
        idempotency_key="k1",
        event_type=EventType.PAYMENT,
        payer_account="alice@okaxis",
        payee_account="swiggy@okhdfcbank",
        amount_minor=15000,
    )
    out1 = await use_case.execute(req1)
    assert isinstance(out1, CreatedOutcome)

    # Same body replay
    out2 = await use_case.execute(req1)
    assert isinstance(out2, ReplayOutcome)
    assert out2.event_id == out1.event_id

    # Different body conflict
    req1_diff = IngestRequest(
        idempotency_key="k1",
        event_type=EventType.PAYMENT,
        payer_account="alice@okaxis",
        payee_account="swiggy@okhdfcbank",
        amount_minor=99999,
    )
    with pytest.raises(ConflictError):
        await use_case.execute(req1_diff)

    # Fill watermark and verify 503 OverloadError
    await use_case.execute(
        IngestRequest(
            idempotency_key="k2",
            event_type=EventType.PAYMENT,
            payer_account="bob@okaxis",
            payee_account="zomato@oksbi",
            amount_minor=25000,
        )
    )
    with pytest.raises(OverloadError):
        await use_case.execute(
            IngestRequest(
                idempotency_key="k3",
                event_type=EventType.PAYMENT,
                payer_account="carol@okaxis",
                payee_account="zepto@okicici",
                amount_minor=5000,
            )
        )
