"""Synthetic settlement CSV generator with controlled mismatch injection."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ledgerflow.domain.models import SettlementRow


@dataclass(frozen=True, slots=True)
class LedgerItem:
    """Minimal posted ledger reference used to build a settlement file."""

    idempotency_key: str
    amount_minor: int
    posted_at: datetime


@dataclass(frozen=True, slots=True)
class GeneratedSettlement:
    """Settlement rows paired with ground-truth injected mismatch metadata."""

    rows: list[SettlementRow]
    injected_amount_diffs: set[str]
    injected_missing_in_settlement: set[str]
    injected_missing_in_ledger: set[str]


def generate_settlement_rows(
    ledger_items: Sequence[LedgerItem],
    *,
    seed: int = 42,
    missing_in_settlement_rate: float = 0.04,
    amount_diff_rate: float = 0.05,
    missing_in_ledger_count: int = 10,
    anomaly_amount_tamper_rate: float = 0.03,
) -> GeneratedSettlement:
    """Build a bank settlement CSV matching ledger items with controlled mismatches."""
    rng = random.Random(seed)
    rows: list[SettlementRow] = []
    amount_diffs: set[str] = set()
    missing_in_settlement: set[str] = set()
    missing_in_ledger: set[str] = set()

    for item in ledger_items:
        # Missing in settlement
        if rng.random() < missing_in_settlement_rate:
            missing_in_settlement.add(item.idempotency_key)
            continue

        settled_amt = item.amount_minor
        lag_minutes = rng.randint(5, 180)
        # Normal amount discrepancy (rounding/fee) vs dramatic anomaly tampering
        r = rng.random()
        if r < anomaly_amount_tamper_rate:
            # Tamper strongly (e.g., 3x to 8x or cut to 10%)
            if rng.random() < 0.5:
                settled_amt = max(100, int(item.amount_minor * rng.uniform(3.0, 8.0)))
            else:
                settled_amt = max(100, int(item.amount_minor * rng.uniform(0.05, 0.25)))
            lag_minutes = rng.randint(720, 2880)
            amount_diffs.add(item.idempotency_key)
        elif r < anomaly_amount_tamper_rate + amount_diff_rate:
            delta = rng.randint(1, max(50, int(item.amount_minor * 0.03)))
            settled_amt = max(100, item.amount_minor + rng.choice([-delta, delta]))
            amount_diffs.add(item.idempotency_key)

        rows.append(
            SettlementRow(
                external_ref=item.idempotency_key,
                amount_minor=settled_amt,
                settled_at=item.posted_at + timedelta(minutes=lag_minutes),
            )
        )

    # Phantom bank settlements missing from our ledger
    base_time = ledger_items[-1].posted_at if ledger_items else datetime.now(UTC)
    for i in range(missing_in_ledger_count):
        ref = f"bank-orphan-{seed}-{i:04d}"
        missing_in_ledger.add(ref)
        rows.append(
            SettlementRow(
                external_ref=ref,
                amount_minor=rng.randint(50_000, 12_000_000),
                settled_at=base_time + timedelta(minutes=rng.randint(-120, 120)),
            )
        )

    rng.shuffle(rows)
    return GeneratedSettlement(
        rows=rows,
        injected_amount_diffs=amount_diffs,
        injected_missing_in_settlement=missing_in_settlement,
        injected_missing_in_ledger=missing_in_ledger,
    )
