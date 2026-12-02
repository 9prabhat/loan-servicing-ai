"""Reducing-balance amortisation, the way Indian lenders compute EMIs.

EMI = P * r * (1 + r)^n / ((1 + r)^n - 1), with r = annual rate / 12, rounded to the rupee.
Each instalment's interest is the opening balance x r, rounded to the paisa; the last
instalment absorbs the rounding so the balance closes at exactly zero.
"""

from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, getcontext

from .money import D, paise, rupees

getcontext().prec = 34


@dataclass(frozen=True)
class Instalment:
    n: int
    due_date: date
    opening: Decimal
    emi: Decimal
    interest: Decimal
    principal: Decimal
    closing: Decimal

    def as_dict(self) -> dict:
        d = asdict(self)
        d["due_date"] = self.due_date.isoformat()
        for k in ("opening", "emi", "interest", "principal", "closing"):
            d[k] = f"{d[k]:.2f}"
        return d


def monthly_rate(annual_rate_pct: Decimal) -> Decimal:
    return D(annual_rate_pct) / Decimal(100) / Decimal(12)


def emi(principal: Decimal, annual_rate_pct: Decimal, months: int) -> Decimal:
    p, r = D(principal), monthly_rate(annual_rate_pct)
    if months <= 0:
        raise ValueError("tenure must be at least one month")
    if r == 0:
        return rupees(p / months)
    f = (1 + r) ** months
    return rupees(p * r * f / (f - 1))


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def schedule(principal: Decimal, annual_rate_pct: Decimal, months: int, first_due: date,
             emi_amount: Decimal | None = None) -> list[Instalment]:
    r = monthly_rate(annual_rate_pct)
    amount = D(emi_amount) if emi_amount is not None else emi(principal, annual_rate_pct, months)
    bal = paise(D(principal))
    rows: list[Instalment] = []
    for n in range(1, months + 1):
        interest = paise(bal * r)
        pay = amount
        if n == months or bal + interest <= amount:
            pay = bal + interest
        princ = pay - interest
        closing = bal - princ
        rows.append(Instalment(n, add_months(first_due, n - 1), bal, pay, interest, princ, closing))
        bal = closing
        if bal <= 0:
            break
    return rows


def balance_after(rows: list[Instalment], paid_count: int, principal: Decimal) -> Decimal:
    return rows[paid_count - 1].closing if paid_count > 0 else paise(D(principal))
