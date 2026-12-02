"""Synthetic data: 50 borrowers, including the demo personas Priya Sharma and Rahul Verma.

Schedules are built here with the finance module (the LMS stores them). Deterministic: the same seed
always produces the same customers, loans, payments, charges and service requests.

    python -m core_backend.seed            # loads into mock-enterprise at MOCK_ENTERPRISE_URL
"""

from __future__ import annotations

import argparse
import asyncio
import random
from datetime import UTC, date, datetime, timedelta

from . import clock
from .finance import D, add_months, emi, late_charge, schedule

FIRST = ["Aarav", "Vivaan", "Aditya", "Arjun", "Sai", "Reyansh", "Krishna", "Ishaan", "Rohan", "Kabir", "Ananya", "Diya", "Isha",
         "Kavya", "Meera", "Neha", "Pooja", "Riya", "Sneha", "Tanvi", "Vikram", "Rajesh", "Sunil", "Amit", "Deepak", "Nikhil",
         "Sanjay", "Lakshmi", "Divya", "Swati", "Harsh", "Manish", "Gaurav", "Kiran", "Farhan", "Imran", "Simran", "Gurpreet"]
FATHERS = ["Ramesh", "Suresh", "Mahesh", "Rajendra", "Prakash", "Ashok", "Vijay", "Anil", "Mohan", "Gopal", "Harish", "Naresh",
           "Dinesh", "Satish", "Mukesh", "Arvind", "Kailash", "Ravindra", "Shankar", "Om Prakash"]
LAST = ["Sharma", "Verma", "Iyer", "Nair", "Reddy", "Patel", "Shah", "Gupta", "Mehta", "Joshi", "Kulkarni", "Desai", "Rao",
        "Menon", "Singh", "Chopra", "Bose", "Das", "Khan", "Pillai", "Agarwal", "Bhat", "Kapoor", "Saxena"]
CITIES = ["Mumbai", "Pune", "Bengaluru", "Chennai", "Hyderabad", "Delhi", "Kolkata", "Ahmedabad", "Jaipur", "Lucknow", "Kochi", "Indore"]
PRODUCT = {"HL": ((1500000, 9000000), (180, 300), ("8.40", "8.75", "9.10", "9.50")),
           "PL": ((100000, 1500000), (12, 60), ("11.50", "12.75", "13.50", "14.25", "15.00")),
           "AL": ((300000, 1500000), (36, 84), ("9.25", "9.75", "10.50"))}


def build_loan(loan_id: str, customer_id: str, product: str, principal: int, rate: str, rate_type: str, months: int,
               disbursed: date, first_due: date, purpose: str = "personal") -> dict:
    rows = schedule(D(principal), D(rate), months, first_due)
    return {"loan_id": loan_id, "customer_id": customer_id, "product": product, "purpose": purpose,
            "principal": f"{principal:.2f}", "annual_rate": rate, "rate_type": rate_type, "tenure_months": months,
            "emi": f"{emi(D(principal), D(rate), months):.2f}", "disbursed_on": disbursed.isoformat(),
            "first_due_date": first_due.isoformat(), "status": "active", "instalments": [r.as_dict() for r in rows]}


def pay_through(loan: dict, upto: date, skip: set[int] = frozenset(), mode: str = "NACH", rng: random.Random | None = None) -> list[dict]:
    out = []
    for r in loan["instalments"]:
        due = date.fromisoformat(r["due_date"])
        if due > upto or r["n"] in skip:
            continue
        late = rng.random() < 0.08 if rng else False
        paid_on = due + timedelta(days=rng.randint(1, 6)) if late else due
        out.append({"loan_id": loan["loan_id"], "paid_on": paid_on.isoformat(), "amount": r["emi"],
                    "mode": "UPI" if late else mode, "utr": f"{loan['loan_id'][:2]}{loan['loan_id'][-4:]}{r['n']:03d}{due:%y%m%d}",
                    "applied_to_n": r["n"]})
    return out


def build_seed(today: date | None = None) -> tuple[dict, dict]:
    today = today or clock.today()
    rng = random.Random(42)
    customers, loans, payments, charges, srs = [], [], [], [], []

    def ts(d: date, hour: int = 10) -> str:
        return datetime(d.year, d.month, d.day, hour, rng.randint(0, 59), tzinfo=UTC).isoformat()

    # --- Demo personas (DEMO-SCRIPT.md) ----------------------------------------------------------------
    customers += [
        {"customer_id": "C0001", "name": "Priya Sharma", "mobile": "9820041210", "email": "priya.sharma@example.com",
         "dob": "1989-08-14", "father_name": "Rakesh Sharma", "city": "Mumbai"},
        {"customer_id": "C0002", "name": "Rahul Verma", "mobile": "9987051247", "email": "rahul.verma@example.com",
         "dob": "1992-02-03", "father_name": "Suresh Verma", "city": "Pune"},
    ]
    last_due = date(today.year, today.month, 5) if today.day >= 5 else add_months(date(today.year, today.month, 5), -1)
    hl = build_loan("HL-0042-7781", "C0001", "HL", 2500000, "8.75", "floating", 240, add_months(last_due, -55) - timedelta(days=26),
                    add_months(last_due, -55))
    pl = build_loan("PL-0107-4417", "C0001", "PL", 300000, "13.50", "fixed", 36, add_months(last_due, -17) - timedelta(days=26),
                    add_months(last_due, -17))
    rv = build_loan("PL-0093-2290", "C0002", "PL", 200000, "15.00", "fixed", 24, add_months(last_due, -11) - timedelta(days=26),
                    add_months(last_due, -11))
    loans += [hl, pl, rv]
    payments += pay_through(hl, today) + pay_through(pl, add_months(last_due, -1)) + pay_through(rv, add_months(last_due, -1))
    lc, lc_gst = late_charge("PL")
    charges += [
        {"loan_id": pl["loan_id"], "kind": "late_payment", "amount": f"{lc:.2f}", "gst": f"{lc_gst:.2f}",
         "levied_on": (last_due + timedelta(days=5)).isoformat(), "status": "unpaid"},
        {"loan_id": rv["loan_id"], "kind": "bounce", "amount": f"{lc:.2f}", "gst": f"{lc_gst:.2f}",
         "levied_on": last_due.isoformat(), "status": "unpaid"},
    ]
    prev = add_months(last_due, -1)
    srs.append({"sr_id": "SR-482913", "customer_id": "C0001", "loan_id": hl["loan_id"], "category": "payment_not_reflecting",
                "priority": "normal", "status": "resolved",
                "description": f"Customer says the EMI debited on {prev.day} {prev:%b %Y} still shows unpaid.",
                "resolution_note": f"The EMI of ₹22,093 debited on {prev.day} {prev:%b %Y} was received by NACH and applied on "
                                   f"{prev.day + 2} {prev:%b %Y}. No late charge was levied.",
                "created_at": ts(prev + timedelta(days=1), 11), "resolved_at": ts(prev + timedelta(days=3), 16),
                "events": [{"at": ts(prev + timedelta(days=1), 11), "actor": "chat", "to_status": "new", "note": "Request raised."},
                           {"at": ts(prev + timedelta(days=1), 15), "actor": "ops:anita", "from_status": "new", "to_status": "assigned"},
                           {"at": ts(prev + timedelta(days=2), 10), "actor": "ops:anita", "from_status": "assigned", "to_status": "in_progress",
                            "note": "Checked the NACH return file."},
                           {"at": ts(prev + timedelta(days=3), 16), "actor": "ops:anita", "from_status": "in_progress", "to_status": "resolved",
                            "note": "Payment found and applied."}]})

    # --- 48 more borrowers ----------------------------------------------------------------------------
    used_ids = {l["loan_id"] for l in loans}
    used_mobiles = {c["mobile"] for c in customers}
    for i in range(3, 51):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        mobile = str(rng.randint(6000000000, 9999999999))
        while mobile in used_mobiles:
            mobile = str(rng.randint(6000000000, 9999999999))
        used_mobiles.add(mobile)
        cid = f"C{i:04d}"
        customers.append({"customer_id": cid, "name": f"{first} {last}", "mobile": mobile,
                          "email": f"{first.lower()}.{last.lower()}{i}@example.com",
                          "dob": date(rng.randint(1965, 2000), rng.randint(1, 12), rng.randint(1, 28)).isoformat(),
                          "father_name": f"{rng.choice(FATHERS)} {last}", "city": rng.choice(CITIES)})
        for _ in range(1 if rng.random() < 0.7 else 2):
            product = rng.choices(["HL", "PL", "AL"], weights=[3, 4.5, 2.5])[0]
            (lo, hi), (tmin, tmax), rates = PRODUCT[product]
            principal = rng.randrange(lo, hi, 10000)
            months = rng.randrange(tmin, tmax + 1, 12) if product != "PL" else rng.choice([12, 24, 36, 48, 60])
            rate_type = "floating" if product == "HL" and rng.random() < 0.8 else ("floating" if rng.random() < 0.1 else "fixed")
            purpose = "business" if rng.random() < 0.1 else "personal"
            elapsed = rng.randint(3, min(months - 1, 60))
            first_due = add_months(last_due, -(elapsed - 1))
            lid = f"{product}-{rng.randint(1, 9999):04d}-{rng.randint(1000, 9999):04d}"
            while lid in used_ids:
                lid = f"{product}-{rng.randint(1, 9999):04d}-{rng.randint(1000, 9999):04d}"
            used_ids.add(lid)
            loan = build_loan(lid, cid, product, principal, rng.choice(rates), rate_type, months,
                              first_due - timedelta(days=rng.randint(20, 30)), first_due, purpose)
            loans.append(loan)
            missed = rng.random() < 0.2
            skip = {elapsed} if missed else set()
            if missed and rng.random() < 0.3:
                skip.add(elapsed - 1)
            payments += pay_through(loan, today, skip=skip, rng=rng)
            for n in sorted(skip):
                due = date.fromisoformat(loan["instalments"][n - 1]["due_date"])
                c, g = late_charge(product)
                charges.append({"loan_id": lid, "kind": rng.choice(["bounce", "late_payment"]), "amount": f"{c:.2f}",
                                "gst": f"{g:.2f}", "levied_on": (due + timedelta(days=3)).isoformat(), "status": "unpaid"})
            if rng.random() < 0.35:
                cat = rng.choice(["payment_not_reflecting", "charge_dispute", "noc_request", "contact_change", "foreclosure_letter"])
                opened = today - timedelta(days=rng.randint(2, 60))
                status = rng.choice(["new", "assigned", "in_progress", "resolved", "closed"])
                events = [{"at": ts(opened), "actor": "chat", "to_status": "new", "note": "Request raised."}]
                flow = ["new", "assigned", "in_progress", "resolved", "closed"]
                for a, b in zip(flow, flow[1:flow.index(status) + 1]):
                    events.append({"at": ts(opened + timedelta(days=flow.index(b)), 12), "actor": "ops", "from_status": a, "to_status": b})
                resolved = status in ("resolved", "closed")
                srs.append({"sr_id": f"SR-{rng.randint(100000, 999999)}", "customer_id": cid, "loan_id": lid, "category": cat,
                            "priority": "normal", "status": status, "description": f"{cat.replace('_', ' ').capitalize()} raised by customer.",
                            "resolution_note": "Resolved; customer informed by email." if resolved else None,
                            "created_at": ts(opened), "resolved_at": ts(opened + timedelta(days=3), 17) if resolved else None,
                            "events": events})
    lms = {"reset": True, "customers": customers, "loans": loans, "payments": payments, "charges": charges}
    crm = {"reset": True, "service_requests": srs}
    return lms, crm


async def load(lms_client, crm_client, today: date | None = None) -> dict:
    lms, crm = build_seed(today)
    a = await lms_client.bulk_import(lms)
    b = await crm_client.bulk_import(crm)
    return a | b


async def _main() -> None:
    from .config import get_settings
    from .integrations.crm import CRMClient
    from .integrations.http import ServiceClient
    from .integrations.lms import LMSClient
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.parse_args()
    s = get_settings()
    clock.configure(s.app_today)
    http = ServiceClient("mock-enterprise", s.mock_enterprise_url, timeout_s=60)
    try:
        print(await load(LMSClient(http), CRMClient(http)))
    finally:
        await http.aclose()


if __name__ == "__main__":
    asyncio.run(_main())
