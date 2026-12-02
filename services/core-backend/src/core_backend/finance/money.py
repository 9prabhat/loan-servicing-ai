"""Money helpers. All arithmetic is Decimal; floats never touch an amount."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

PAISE = Decimal("0.01")
RUPEE = Decimal("1")


def D(value: object) -> Decimal:
    """Parse a number or numeric string into Decimal (never via float)."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):  # accepted only from trusted literals in tests
        return Decimal(str(value))
    return Decimal(str(value).replace(",", "").replace("₹", "").strip())


def paise(value: Decimal) -> Decimal:
    return D(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def rupees(value: Decimal) -> Decimal:
    return D(value).quantize(RUPEE, rounding=ROUND_HALF_UP)


def inr(value: Decimal, decimals: int = 2) -> str:
    """Indian grouping: 2233947.6 -> '22,33,947.60' (no symbol)."""
    q = paise(value) if decimals == 2 else rupees(value)
    sign = "-" if q < 0 else ""
    q = abs(q)
    whole, _, frac = f"{q:.{decimals}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}" if decimals else f"{sign}{whole}"


def rs(value: Decimal, decimals: int = 2) -> str:
    """'₹22,33,947.60' — the form replies and cards use."""
    return "₹" + inr(value, decimals)
