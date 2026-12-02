"""Finance against hand-checked numbers. Every figure the agent says comes from this code."""

from datetime import date
from decimal import Decimal

import pytest

from core_backend.finance import (
    D, Row, add_months, emi, financial_year, foreclosure_charge_rate, foreclosure_quote, inr, late_charge,
    position, rs, schedule, statement,
)

HL = {"loan_id": "HL-0042-7781", "product": "HL", "purpose": "personal", "principal": "2500000.00",
      "annual_rate": "8.75", "rate_type": "floating", "tenure_months": 240, "disbursed_on": "2022-03-10"}
TODAY = date(2026, 11, 27)


def rows_for(loan: dict, first_due: date, paid_through: int, unpaid: set[int] = frozenset()) -> list[Row]:
    out = []
    for i in schedule(D(loan["principal"]), D(loan["annual_rate"]), loan["tenure_months"], first_due):
        paid = i.n <= paid_through and i.n not in unpaid
        status = "paid" if paid else ("overdue" if i.due_date < TODAY else "due")
        out.append(Row(i.n, i.due_date, i.opening, i.emi, i.interest, i.principal, i.closing, status))
    return out


# --- EMI and schedule -------------------------------------------------------------------------

def test_emi_home_loan_hand_checked():
    # 25,00,000 at 8.75% for 240 months: r = 0.0072916..., EMI = 22,093 (any EMI calculator agrees)
    assert emi(D("2500000"), D("8.75"), 240) == Decimal("22093")


def test_emi_zero_rate_and_bad_tenure():
    assert emi(D("120000"), D("0"), 12) == Decimal("10000")
    with pytest.raises(ValueError):
        emi(D("1000"), D("10"), 0)


def test_schedule_closes_at_exactly_zero_and_repays_principal():
    rows = schedule(D("2500000"), D("8.75"), 240, date(2022, 4, 5))
    assert len(rows) == 240
    assert rows[-1].closing == Decimal("0.00")
    assert sum(r.principal for r in rows) == Decimal("2500000.00")
    # first instalment: interest = 25,00,000 x 8.75% / 12 = 18,229.17; principal = 22,093 - 18,229.17
    assert rows[0].interest == Decimal("18229.17")
    assert rows[0].principal == Decimal("3863.83")
    assert rows[0].closing == Decimal("2496136.17")
    # every row but the last pays exactly the EMI; each opening equals the previous closing
    assert all(r.emi == Decimal("22093") for r in rows[:-1])
    assert all(a.closing == b.opening for a, b in zip(rows, rows[1:]))
    assert rows[56].due_date == date(2026, 12, 5)


def test_add_months_clamps_to_month_end():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2026, 11, 5), 2) == date(2027, 1, 5)


# --- Position and foreclosure -----------------------------------------------------------------

def test_position_counts_overdue_and_next_due():
    rows = rows_for(HL, date(2022, 4, 5), paid_through=56, unpaid={56})
    pos = position(rows, TODAY, D(HL["principal"]))
    assert pos.last_due_date == date(2026, 11, 5)
    assert pos.principal_outstanding == rows[55].closing
    assert [r.n for r in pos.overdue_emis] == [56]
    assert pos.overdue_amount == Decimal("22093")
    assert pos.next_due.n == 57 and pos.next_due.due_date == date(2026, 12, 5)
    assert pos.emis_left == 185  # 184 future + 1 overdue


def test_foreclosure_floating_individual_has_no_charge_rbi_2025():
    rows = rows_for(HL, date(2022, 4, 5), paid_through=56)
    q = foreclosure_quote(HL, rows, [], TODAY)
    principal = rows[55].closing
    # interest from the last due date (5 Nov) to today (27 Nov) = 22 days, actual/365
    expected_interest = (principal * Decimal("0.0875") * 22 / 365).quantize(Decimal("0.01"))
    assert q.interest_from == date(2026, 11, 5)
    assert q.accrued_interest == expected_interest
    assert q.foreclosure_charge == Decimal("0.00") and q.gst_on_foreclosure_charge == Decimal("0.00")
    assert "RBI" in q.charge_reason
    assert q.total == principal + expected_interest
    assert q.valid_until == date(2026, 11, 30)
    assert sum(v for _, v in q.lines) == q.total


def test_foreclosure_fixed_rate_adds_charge_and_18pct_gst():
    pl = {"loan_id": "PL-0107-4417", "product": "PL", "purpose": "personal", "principal": "300000.00",
          "annual_rate": "13.5", "rate_type": "fixed", "tenure_months": 36, "disbursed_on": "2025-05-10"}
    rows = rows_for(pl, date(2025, 6, 5), paid_through=18, unpaid={18})
    charges = [{"amount": "500.00", "gst": "90.00", "status": "unpaid", "levied_on": "2026-11-10"},
               {"amount": "500.00", "gst": "90.00", "status": "waived", "levied_on": "2026-03-10"}]
    q = foreclosure_quote(pl, rows, charges, TODAY)
    principal = rows[17].closing  # instalment 18 (5 Nov 2026) has fallen due, so its principal is in "overdue"
    assert q.overdue_count == 1 and q.overdue_emis == rows[17].emi
    assert q.unpaid_charges == Decimal("590.00")  # the waived charge is excluded
    assert q.foreclosure_charge == (principal * Decimal("0.04")).quantize(Decimal("0.01"))
    assert q.gst_on_foreclosure_charge == (q.foreclosure_charge * Decimal("0.18")).quantize(Decimal("0.01"))
    assert q.total == sum(v for _, v in q.lines)
    assert "fixed-rate" in q.charge_reason


@pytest.mark.parametrize("product,rate_type,purpose,expected", [
    ("HL", "floating", "personal", Decimal("0")),
    ("PL", "floating", "personal", Decimal("0")),
    ("HL", "floating", "business", Decimal("0.02")),
    ("HL", "fixed", "personal", Decimal("0.02")),
    ("PL", "fixed", "personal", Decimal("0.04")),
    ("AL", "fixed", "personal", Decimal("0.05")),
])
def test_foreclosure_charge_policy_table(product, rate_type, purpose, expected):
    rate, reason = foreclosure_charge_rate(product=product, rate_type=rate_type, purpose=purpose)
    assert rate == expected and reason


def test_late_charge_is_flat_with_gst():
    assert late_charge("PL") == (Decimal("500"), Decimal("90.00"))


# --- Statement --------------------------------------------------------------------------------

def test_statement_for_financial_year():
    rows = rows_for(HL, date(2022, 4, 5), paid_through=56)
    start, end = financial_year(TODAY)
    assert (start, end) == (date(2026, 4, 1), date(2027, 3, 31))
    payments = [{"paid_on": r.due_date.isoformat(), "amount": "22093.00", "mode": "NACH", "utr": f"U{r.n}"}
                for r in rows if r.status == "paid"]
    s = statement(HL, rows, payments, [], start, end)
    assert s["opening_balance"] == f"{rows[47].closing:.2f}"   # closing after 5 Mar 2026 (n=48)
    assert s["emis_due"] == 12 and s["emis_paid"] == 8         # Apr..Mar due; Apr..Nov paid
    assert D(s["principal_repaid"]) + D(s["interest_paid"]) == D(s["amount_paid"]) == 8 * Decimal("22093")
    assert len(s["payments"]) == 8
    assert financial_year(date(2027, 2, 1)) == (date(2026, 4, 1), date(2027, 3, 31))


# --- Formatting -------------------------------------------------------------------------------

@pytest.mark.parametrize("value,decimals,expected", [
    ("2233947.6", 2, "22,33,947.60"), ("500", 2, "500.00"), ("100000", 2, "1,00,000.00"),
    ("22093", 0, "22,093"), ("12345678.005", 2, "1,23,45,678.01"), ("-1500", 2, "-1,500.00"), ("0.5", 0, "1"),
])
def test_indian_number_format(value, decimals, expected):
    assert inr(D(value), decimals) == expected


def test_rupee_symbol_and_parsing():
    assert rs(D("22093"), 0) == "₹22,093"
    assert D("₹22,33,947.60") == Decimal("2233947.60")
