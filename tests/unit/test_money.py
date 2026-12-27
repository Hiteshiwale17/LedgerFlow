"""Unit tests for Money value object (integer paise only, INR Indian grouping)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ledgerflow.domain.money import Money


def test_rejects_float_and_bool() -> None:
    with pytest.raises(TypeError):
        Money(12.50)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money(True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money.from_rupees(12.34)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money.from_rupees(False)  # type: ignore[arg-type]


def test_positive_validation() -> None:
    assert Money.positive(100).minor == 100
    with pytest.raises(ValueError):
        Money.positive(0)
    with pytest.raises(ValueError):
        Money.positive(-50)


def test_from_rupees_and_to_decimal() -> None:
    m1 = Money.from_rupees("1234.50")
    assert m1.minor == 123450
    assert m1.to_decimal() == Decimal("1234.50")
    m2 = Money.from_rupees(Decimal("99.99"))
    assert m2.minor == 9999


@pytest.mark.parametrize(
    ("paise", "expected"),
    [
        (0, "₹0.00"),
        (50, "₹0.50"),
        (99900, "₹999.00"),
        (100000, "₹1,000.00"),
        (123450, "₹1,234.50"),
        (12345050, "₹1,23,450.50"),
        (1234567890, "₹1,23,45,678.90"),
        (-123450, "-₹1,234.50"),
    ],
)
def test_format_inr(paise: int, expected: str) -> None:
    assert Money(paise).format_inr() == expected


def test_currency_mismatch() -> None:
    with pytest.raises(ValueError):
        _ = Money(100, "INR") + Money(100, "USD")
    with pytest.raises(ValueError):
        _ = Money(100, "INR") - Money(50, "USD")
    with pytest.raises(ValueError):
        Money(100, "inr")
