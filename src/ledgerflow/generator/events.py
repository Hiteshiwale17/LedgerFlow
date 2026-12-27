"""Deterministic seeded UPI-style payment event generator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from ledgerflow.domain.enums import EventType

FIRST_NAMES = (
    "aarav",
    "ananya",
    "rohan",
    "priya",
    "vikram",
    "neha",
    "kabir",
    "ishita",
    "arjun",
    "diya",
    "siddharth",
    "meera",
    "kunal",
    "tanvi",
    "aditya",
    "riya",
)

MERCHANTS = (
    "swiggy",
    "zomato",
    "bigbasket",
    "flipkart",
    "amazonpay",
    "uberindia",
    "bookmyshow",
    "zepto",
    "credpay",
    "myntra",
    "dmart",
    "blinkit",
)

BANKS = ("okaxis", "okhdfcbank", "oksbi", "okicici", "ybl", "ibl", "paytm")

BLOCKED_ACCOUNTS = ("blocked.user@okaxis", "sanctioned.acct@oksbi", "frozen.merchant@okhdfcbank")


@dataclass(frozen=True, slots=True)
class GeneratedEventPayload:
    """Event submission payload paired with its idempotency key and optional anomaly tag."""

    idempotency_key: str
    event_type: str
    payer_account: str
    payee_account: str
    amount_minor: int
    currency: str
    payload: dict[str, Any]
    is_duplicate: bool = False
    anomaly_kind: str | None = None


def _sample_amount_paise(rng: random.Random, *, drift_shift: bool = False) -> int:
    """Log-normal realistic INR transaction amount in integer paise."""
    mu = 12.2 if drift_shift else 10.6  # ~₹2000 normal vs ~₹10000 shifted
    sigma = 0.85
    val = int(math.exp(rng.gauss(mu, sigma)))
    return max(100, min(val, 50_000_000))  # ₹1 to ₹5,00,000


def _pick_event_type(rng: random.Random) -> EventType:
    r = rng.random()
    if r < 0.90:
        return EventType.PAYMENT
    if r < 0.98:
        return EventType.REFUND
    return EventType.REVERSAL


class EventGenerator:
    """Seeded deterministic generator for UPI-style payment events."""

    def __init__(
        self,
        *,
        seed: int = 42,
        duplicate_rate: float = 0.05,
        bad_data_rate: float = 0.0,
        permanent_failure_rate: float = 0.01,
        anomaly_rate: float = 0.03,
        drift_shift: bool = False,
        key_prefix: str = "evt",
    ) -> None:
        self.rng = random.Random(seed)
        self.duplicate_rate = duplicate_rate
        self.bad_data_rate = bad_data_rate
        self.permanent_failure_rate = permanent_failure_rate
        self.anomaly_rate = anomaly_rate
        self.drift_shift = drift_shift
        self.key_prefix = key_prefix
        self._seq = 0
        self._history: list[GeneratedEventPayload] = []

    def next_event(self) -> GeneratedEventPayload:
        """Generate the next synthetic event payload deterministically."""
        # Replay a previous event to test idempotent deduplication
        if self._history and self.rng.random() < self.duplicate_rate:
            prev = self.rng.choice(self._history)
            return GeneratedEventPayload(
                idempotency_key=prev.idempotency_key,
                event_type=prev.event_type,
                payer_account=prev.payer_account,
                payee_account=prev.payee_account,
                amount_minor=prev.amount_minor,
                currency=prev.currency,
                payload=dict(prev.payload),
                is_duplicate=True,
                anomaly_kind=prev.anomaly_kind,
            )

        self._seq += 1
        key = f"{self.key_prefix}-{self._seq:08d}-{self.rng.randint(1000, 9999)}"
        event_type = _pick_event_type(self.rng)
        payer = f"{self.rng.choice(FIRST_NAMES)}.{self.rng.randint(1, 99)}@{self.rng.choice(BANKS)}"
        payee = f"{self.rng.choice(MERCHANTS)}@{self.rng.choice(BANKS)}"
        amount_minor = _sample_amount_paise(self.rng, drift_shift=self.drift_shift)
        anomaly_kind: str | None = None

        # Bad data injection (invalid amount or invalid account handle)
        if self.bad_data_rate > 0 and self.rng.random() < self.bad_data_rate:
            if self.rng.random() < 0.5:
                amount_minor = -abs(amount_minor)
            else:
                payer = "INVALID_UPI_HANDLE"
            return GeneratedEventPayload(
                idempotency_key=key,
                event_type=event_type.value,
                payer_account=payer,
                payee_account=payee,
                amount_minor=amount_minor,
                currency="INR",
                payload={"note": "bad_data_injected"},
                is_duplicate=False,
                anomaly_kind="bad_data",
            )

        # Blocked account injection -> triggers PermanentError -> DLQ
        if self.permanent_failure_rate > 0 and self.rng.random() < self.permanent_failure_rate:
            payer = self.rng.choice(BLOCKED_ACCOUNTS)

        # Synthetic fraud/anomaly injection for ML evaluation
        if self.anomaly_rate > 0 and self.rng.random() < self.anomaly_rate:
            kind = self.rng.choice(["odd_hour_high_value", "round_structuring", "payer_burst"])
            anomaly_kind = kind
            if kind == "odd_hour_high_value":
                amount_minor = self.rng.randint(8_000_000, 25_000_000)
            elif kind == "round_structuring":
                amount_minor = self.rng.choice([4_900_000, 9_900_000, 14_900_000])
            else:
                payer = "burst.suspect@okaxis"
                amount_minor = self.rng.randint(2_500_000, 7_500_000)

        payload: dict[str, Any] = {
            "channel": "UPI",
            "merchant_cat": self.rng.choice(["food", "retail", "mobility", "bills", "grocery"]),
            "device": self.rng.choice(["android", "ios"]),
            "hour_hint": self.rng.randint(0, 4)
            if (anomaly_kind == "odd_hour_high_value" or self.drift_shift)
            else self.rng.randint(9, 21),
        }
        if anomaly_kind:
            payload["synthetic_anomaly"] = anomaly_kind

        gen = GeneratedEventPayload(
            idempotency_key=key,
            event_type=event_type.value,
            payer_account=payer,
            payee_account=payee,
            amount_minor=amount_minor,
            currency="INR",
            payload=payload,
            is_duplicate=False,
            anomaly_kind=anomaly_kind,
        )
        # Keep a bounded recent window for duplicate replay
        self._history.append(gen)
        if len(self._history) > 500:
            self._history.pop(0)
        return gen

    def generate_batch(self, count: int) -> list[GeneratedEventPayload]:
        """Generate exactly `count` synthetic events."""
        return [self.next_event() for _ in range(count)]
