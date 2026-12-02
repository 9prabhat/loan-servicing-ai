"""Foreclosure quotes, loan position and statements, computed from LMS records.

Inputs are plain dicts/rows as the LMS returns them, so this module has no I/O and is
exercised directly by unit tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .money import D, paise
from .policy import GST_RATE, foreclosure_charge_rate, policy_for


@dataclass
class Row:
    n: int
    due_date: date
    opening: Decimal
    emi: Decimal
    interest: Decimal
    principal: Decimal
    closing: Decimal
    status: str               # paid | overdue | due
    paid_on: date | None = None

    @classmethod
    def from_lms(cls, r: dict) -> "Row":
        return cls(int(r["n"]), date.fromisoformat(r["due_date"]), D(r["opening"]), D(r["emi"]), D(r["interest"]),
                   D(r["principal"]), D(r["closing"]), r["status"],
                   date.fromisoformat(r["paid_on"]) if r.get("paid_on") else None)


@dataclass
class Position:
    principal_outstanding: Decimal        # balance not yet due
    overdue_emis: list[Row]
    overdue_amount: Decimal
    last_due_date: date | None            # last instalment date on or before as_of
    next_due: Row | None
    emis_left: int                        # instalments not yet paid
    emis_total: int


def position(rows: list[Row], as_of: date, original_principal: Decimal) -> Position:
    rows = sorted(rows, key=lambda r: r.n)
    past = [r for r in rows if r.due_date <= as_of]
    future = [r for r in rows if r.due_date > as_of]
    overdue = [r for r in past if r.status != "paid"]
    # principal not yet due = closing balance of the last instalment that has fallen due
    outstanding = past[-1].closing if past else paise(D(original_principal))
    unpaid = [r for r in rows if r.status != "paid"]
    return Position(
        principal_outstanding=outstanding,
        overdue_emis=overdue,
        overdue_amount=sum((r.emi for r in overdue), Decimal("0")),
        last_due_date=past[-1].due_date if past else None,
        next_due=future[0] if future else None,
        emis_left=len(unpaid),
        emis_total=len(rows),
    )


@dataclass
class ForeclosureQuote:
    loan_id: str
    as_of: date
    valid_until: date
    principal_outstanding: Decimal
    accrued_interest: Decimal
    interest_from: date
    overdue_emis: Decimal
    overdue_count: int
    unpaid_charges: Decimal
    foreclosure_charge: Decimal
    gst_on_foreclosure_charge: Decimal
    total: Decimal
    charge_reason: str
    lines: list[tuple[str, Decimal]] = field(default_factory=list)

    def as_dict(self) -> dict:
        fmt = lambda v: f"{paise(v):.2f}"  # noqa: E731
        return {
            "loan_id": self.loan_id,
            "as_of": self.as_of.isoformat(),
            "valid_until": self.valid_until.isoformat(),
            "principal_outstanding": fmt(self.principal_outstanding),
            "accrued_interest": fmt(self.accrued_interest),
            "interest_from": self.interest_from.isoformat(),
            "overdue_emis": fmt(self.overdue_emis),
            "overdue_count": self.overdue_count,
            "unpaid_charges": fmt(self.unpaid_charges),
            "foreclosure_charge": fmt(self.foreclosure_charge),
            "gst_on_foreclosure_charge": fmt(self.gst_on_foreclosure_charge),
            "total": fmt(self.total),
            "charge_reason": self.charge_reason,
            "lines": [{"label": k, "amount": fmt(v)} for k, v in self.lines],
        }


def foreclosure_quote(loan: dict, rows: list[Row], charges: list[dict], as_of: date) -> ForeclosureQuote:
    """Amount to close the loan on `as_of`.

    principal not yet due + interest accrued since the last due date (actual/365)
    + overdue EMIs + unpaid charges + foreclosure charge (policy) + 18% GST on that charge.
    """
    pos = position(rows, as_of, D(loan["principal"]))
    start = pos.last_due_date or date.fromisoformat(loan["disbursed_on"])
    days = max((as_of - start).days, 0)
    rate = D(loan["annual_rate"]) / Decimal(100)
    accrued = paise(pos.principal_outstanding * rate * days / Decimal(365))
    unpaid_charges = paise(sum((D(c["amount"]) + D(c.get("gst", "0")) for c in charges if c.get("status", "unpaid") == "unpaid"),
                               Decimal("0")))
    pct, reason = foreclosure_charge_rate(product=loan["product"], rate_type=loan["rate_type"], purpose=loan.get("purpose", "personal"))
    fc = paise(pos.principal_outstanding * pct)
    gst = paise(fc * GST_RATE)
    total = paise(pos.principal_outstanding + accrued + pos.overdue_amount + unpaid_charges + fc + gst)
    pol = policy_for(loan["product"])
    lines = [
        ("Principal outstanding", pos.principal_outstanding),
        (f"Interest, {start.day} {start:%b} to {as_of.day} {as_of:%b}", accrued),
        ("Overdue EMIs", pos.overdue_amount),
        ("Unpaid charges", unpaid_charges),
        ("Foreclosure charge", fc),
    ]
    if gst:
        lines.append(("GST on foreclosure charge", gst))
    return ForeclosureQuote(
        loan_id=loan["loan_id"], as_of=as_of, valid_until=as_of + timedelta(days=pol.quote_valid_days),
        principal_outstanding=pos.principal_outstanding, accrued_interest=accrued, interest_from=start,
        overdue_emis=pos.overdue_amount, overdue_count=len(pos.overdue_emis), unpaid_charges=unpaid_charges,
        foreclosure_charge=fc, gst_on_foreclosure_charge=gst, total=total, charge_reason=reason, lines=lines,
    )


def statement(loan: dict, rows: list[Row], payments: list[dict], charges: list[dict], start: date, end: date) -> dict:
    """Statement of account for [start, end]: what fell due, what was paid, how the balance moved."""
    rows = sorted(rows, key=lambda r: r.n)
    in_range = [r for r in rows if start <= r.due_date <= end]
    paid = [r for r in in_range if r.status == "paid"]
    before = [r for r in rows if r.due_date < start]
    opening = before[-1].closing if before else paise(D(loan["principal"]))
    closing = in_range[-1].closing if in_range else opening
    pays = [p for p in payments if start <= date.fromisoformat(p["paid_on"]) <= end]
    chg = [c for c in charges if start <= date.fromisoformat(c["levied_on"]) <= end]
    fmt = lambda v: f"{paise(v):.2f}"  # noqa: E731
    return {
        "loan_id": loan["loan_id"],
        "from": start.isoformat(),
        "to": end.isoformat(),
        "opening_balance": fmt(opening),
        "closing_balance": fmt(closing),
        "emis_due": len(in_range),
        "emis_paid": len(paid),
        "amount_paid": fmt(sum((r.emi for r in paid), Decimal("0"))),
        "principal_repaid": fmt(sum((r.principal for r in paid), Decimal("0"))),
        "interest_paid": fmt(sum((r.interest for r in paid), Decimal("0"))),
        "charges_levied": fmt(sum((D(c["amount"]) + D(c.get("gst", "0")) for c in chg), Decimal("0"))),
        "payments": [{"paid_on": p["paid_on"], "amount": p["amount"], "mode": p.get("mode"), "utr": p.get("utr")} for p in pays],
        "instalments": [{"n": r.n, "due_date": r.due_date.isoformat(), "emi": fmt(r.emi), "principal": fmt(r.principal),
                         "interest": fmt(r.interest), "closing": fmt(r.closing), "status": r.status} for r in in_range],
    }


def financial_year(as_of: date) -> tuple[date, date]:
    """Indian financial year (1 Apr to 31 Mar) containing `as_of`."""
    y = as_of.year if as_of.month >= 4 else as_of.year - 1
    return date(y, 4, 1), date(y + 1, 3, 31)
