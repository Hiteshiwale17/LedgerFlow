"""Harder synthetic labelled anomaly dataset generator for realistic ML evaluation.

Includes:
- Subtle anomalies with SMALL diff_ratio (0.03-0.15) distinguishable via hour/lag/velocity.
- Legitimate large mismatches (0.45-0.95 diff_ratio, e.g. partial settlements / FX reversals)
  that intentionally fool naive `diff_ratio > 0.8` rules.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True, slots=True)
class LabelledMismatchSample:
    """Synthetic mismatch row paired with ground-truth anomaly label."""

    mismatch_id: int
    ledger_amount: int | None
    settled_amount: int | None
    event_time: datetime
    settled_at: datetime
    payer_txn_count_24h: int
    label: int  # 1 = anomaly, 0 = normal mismatch
    kind: str


def generate_labelled_mismatches(
    *,
    count: int = 1200,
    anomaly_rate: float = 0.045,
    legit_large_diff_rate: float = 0.045,
    seed: int = 42,
    start_time: datetime | None = None,
) -> list[LabelledMismatchSample]:
    """Generate a strictly chronological synthetic mismatch dataset with hard edge cases."""
    rng = random.Random(seed)
    base = start_time or datetime(2026, 11, 1, 8, 0, 0, tzinfo=UTC)
    samples: list[LabelledMismatchSample] = []

    for i in range(1, count + 1):
        event_time = base + timedelta(minutes=i * 5)
        r = rng.random()

        if r < anomaly_rate:
            # Hard anomaly mix: subtle skimming, velocity burst, and classic tampering
            kind = rng.choices(
                ["subtle_skim", "burst_small_diff", "amount_tampering"],
                weights=[0.40, 0.35, 0.25],
                k=1,
            )[0]
            if kind == "subtle_skim":
                # Small diff_ratio (0.03-0.15) + unusual lag + elevated velocity
                ledger_amt = max(50_000, int(math.exp(rng.gauss(11.6, 0.65))))
                skim_pct = rng.uniform(0.03, 0.15)
                settled_amt = max(100, int(ledger_amt * (1.0 - skim_pct)))
                settled_at = event_time + timedelta(hours=rng.uniform(14, 56))
                payer_cnt = rng.randint(10, 32)
            elif kind == "burst_small_diff":
                # Small-to-moderate diff_ratio (0.05-0.25) with high 24h payer velocity
                ledger_amt = max(100_000, int(math.exp(rng.gauss(11.9, 0.5))))
                diff_pct = rng.uniform(0.05, 0.25)
                settled_amt = max(100, int(ledger_amt * (1.0 - diff_pct)))
                settled_at = event_time + timedelta(hours=rng.uniform(6, 30))
                payer_cnt = rng.randint(16, 60)
            else:
                # Classic large tampering
                ledger_amt = max(100_000, int(math.exp(rng.gauss(12.0, 0.5))))
                settled_amt = max(100, int(ledger_amt * rng.uniform(2.5, 8.0)))
                settled_at = event_time + timedelta(hours=rng.uniform(18, 72))
                payer_cnt = rng.randint(2, 10)

            samples.append(
                LabelledMismatchSample(
                    mismatch_id=i,
                    ledger_amount=ledger_amt,
                    settled_amount=settled_amt,
                    event_time=event_time,
                    settled_at=settled_at,
                    payer_txn_count_24h=payer_cnt,
                    label=1,
                    kind=kind,
                )
            )
        elif r < anomaly_rate + legit_large_diff_rate:
            # Legitimate large mismatch (partial batch settlement / refund netting):
            # fools naive `diff_ratio > 0.8` rules while lag/velocity remain normal.
            ledger_amt = max(20_000, int(math.exp(rng.gauss(10.5, 0.55))))
            ratio_keep = rng.uniform(0.05, 0.45)
            settled_amt = max(100, int(ledger_amt * ratio_keep))
            settled_at = event_time + timedelta(minutes=rng.randint(30, 300))
            payer_cnt = rng.randint(1, 5)
            samples.append(
                LabelledMismatchSample(
                    mismatch_id=i,
                    ledger_amount=ledger_amt,
                    settled_amount=settled_amt,
                    event_time=event_time,
                    settled_at=settled_at,
                    payer_txn_count_24h=payer_cnt,
                    label=0,
                    kind="legit_large_partial",
                )
            )
        else:
            # Typical minor reconciliation noise: small fee/rounding diff, low velocity, fast settle
            ledger_amt = max(1000, int(math.exp(rng.gauss(10.2, 0.6))))
            diff = rng.randint(10, max(50, int(ledger_amt * 0.025)))
            settled_amt = max(100, ledger_amt + rng.choice([-diff, diff]))
            settled_at = event_time + timedelta(minutes=rng.randint(10, 180))
            payer_cnt = rng.randint(1, 6)
            samples.append(
                LabelledMismatchSample(
                    mismatch_id=i,
                    ledger_amount=ledger_amt,
                    settled_amount=settled_amt,
                    event_time=event_time,
                    settled_at=settled_at,
                    payer_txn_count_24h=payer_cnt,
                    label=0,
                    kind="normal",
                )
            )

    return samples
