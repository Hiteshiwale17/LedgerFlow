"""Money value object representing integer minor units (paise for INR).

Floats and booleans are strictly forbidden everywhere in LedgerFlow.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def _check_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Money minor units must be int (not {type(value).__name__})")
    return value


def _format_indian_int(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    last3 = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last3


@dataclass(frozen=True, slots=True)
class Money:
    """Immutable money amount stored strictly as integer minor units (paise)."""

    minor: int
    currency: str = "INR"

    def __post_init__(self) -> None:
        _check_int(self.minor)
        if (
            not isinstance(self.currency, str)
            or len(self.currency) != 3
            or not self.currency.isupper()
        ):
            raise ValueError(f"Invalid ISO currency code: {self.currency!r}")

    @classmethod
    def positive(cls, minor: int, currency: str = "INR") -> Money:
        """Create a Money object requiring minor > 0."""
        _check_int(minor)
        if minor <= 0:
            raise ValueError(f"Money amount must be positive, got {minor}")
        return cls(minor=minor, currency=currency)

    @classmethod
    def from_rupees(cls, amount: Decimal | str | int, currency: str = "INR") -> Money:
        """Convert rupees (Decimal, str, or int) to integer paise. Rejects float/bool."""
        if isinstance(amount, (float, bool)):
            raise TypeError(
                f"float/bool not allowed for Money.from_rupees: {type(amount).__name__}"
            )
        try:
            dec = Decimal(amount) if not isinstance(amount, Decimal) else amount
        except InvalidOperation as exc:
            raise ValueError(f"Invalid rupee amount: {amount!r}") from exc
        if not dec.is_finite():
            raise ValueError(f"Non-finite rupee amount: {amount!r}")
        paise = int((dec * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return cls(minor=paise, currency=currency)

    def _assert_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"Currency mismatch: {self.currency} vs {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._assert_same_currency(other)
        return Money(minor=self.minor + other.minor, currency=self.currency)

    def __sub__(self, other: Money) -> Money:
        self._assert_same_currency(other)
        return Money(minor=self.minor - other.minor, currency=self.currency)

    def to_decimal(self) -> Decimal:
        return (Decimal(self.minor) / Decimal(100)).quantize(Decimal("0.01"))

    def format_inr(self) -> str:
        """Format paise as INR string using Indian digit grouping, e.g. ₹1,23,456.50."""
        sign = "-" if self.minor < 0 else ""
        abs_minor = abs(self.minor)
        rupees = abs_minor // 100
        paise = abs_minor % 100
        return f"{sign}₹{_format_indian_int(rupees)}.{paise:02d}"
