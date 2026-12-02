"""Per-product policy table. Charges and rules live here, never in the model.

The foreclosure rule follows the RBI (Pre-payment Charges on Loans) Directions, 2025:
no pre-payment / foreclosure charge on floating-rate loans to individuals for
non-business purposes (loans sanctioned or renewed on or after 1 Jan 2026; the
POC applies it to every such loan for clarity).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

GST_RATE = Decimal("0.18")


@dataclass(frozen=True)
class ProductPolicy:
    product: str
    name: str
    foreclosure_pct_fixed: Decimal       # of principal outstanding, before GST
    foreclosure_pct_business: Decimal    # floating-rate but business purpose
    bounce_charge: Decimal               # per dishonoured EMI, before GST
    late_payment_charge: Decimal         # flat per overdue EMI, before GST
    quote_valid_days: int
    foreclosure_turnaround: str


POLICIES: dict[str, ProductPolicy] = {
    "HL": ProductPolicy("HL", "Home loan", Decimal("0.02"), Decimal("0.02"), Decimal("500"), Decimal("500"), 3,
                        "Closure letter within 7 working days of payment"),
    "PL": ProductPolicy("PL", "Personal loan", Decimal("0.04"), Decimal("0.04"), Decimal("500"), Decimal("500"), 3,
                        "Closure letter within 7 working days of payment"),
    "AL": ProductPolicy("AL", "Auto loan", Decimal("0.05"), Decimal("0.05"), Decimal("500"), Decimal("500"), 3,
                        "NOC and hypothecation removal within 10 working days"),
}


def policy_for(product: str) -> ProductPolicy:
    return POLICIES[product]


def foreclosure_charge_rate(*, product: str, rate_type: str, purpose: str, borrower_type: str = "individual") -> tuple[Decimal, str]:
    """Return (rate, reason). Rate applies to principal outstanding; GST is added on top."""
    p = policy_for(product)
    if rate_type == "floating" and borrower_type == "individual" and purpose != "business":
        return Decimal("0"), "No foreclosure charge: floating-rate loan to an individual for non-business use (RBI 2025 Directions)."
    if rate_type == "floating":
        return p.foreclosure_pct_business, f"{p.foreclosure_pct_business * 100:.0f}% of principal outstanding: floating-rate loan for business use."
    return p.foreclosure_pct_fixed, f"{p.foreclosure_pct_fixed * 100:.0f}% of principal outstanding: fixed-rate loan."


def late_charge(product: str) -> tuple[Decimal, Decimal]:
    """Flat late-payment charge per overdue EMI and its GST. Never compounded (RBI penal charges circular, 2023)."""
    amount = policy_for(product).late_payment_charge
    return amount, (amount * GST_RATE).quantize(Decimal("0.01"))
