from datetime import date

import httpx
import pytest

from mock_enterprise.config import Settings
from mock_enterprise.main import create_app

TODAY = date(2026, 11, 27)


@pytest.fixture
async def app():
    app = create_app(Settings(mock_database_url="sqlite+aiosqlite://", app_today=TODAY, mock_latency_ms_min=0,
                              mock_latency_ms_max=0, mock_fault_rate=0.0, mock_public_url="http://pay.test"))
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mock") as c:
        yield c


def instalments(n: int, first_due: date, emi: str = "10000.00"):
    from datetime import date as d
    rows, bal = [], 100000.0
    for i in range(1, n + 1):
        m = first_due.month - 1 + i - 1
        due = d(first_due.year + m // 12, m % 12 + 1, first_due.day)
        rows.append({"n": i, "due_date": due.isoformat(), "opening": f"{bal:.2f}", "emi": emi, "interest": "500.00",
                     "principal": "9500.00", "closing": f"{max(bal - 9500, 0):.2f}"})
        bal -= 9500
    return rows


@pytest.fixture
async def seeded(client):
    body = {
        "reset": True,
        "customers": [
            {"customer_id": "C0001", "name": "Priya Sharma", "mobile": "9820041210", "email": "priya.sharma@example.com",
             "dob": "1989-08-14", "father_name": "Rakesh Sharma", "city": "Mumbai"},
            {"customer_id": "C0002", "name": "Rahul Verma", "mobile": "9987051247", "email": "rahul.verma@example.com",
             "dob": "1992-02-03", "father_name": "Suresh Verma", "city": "Pune"},
        ],
        "loans": [
            {"loan_id": "PL-0107-4417", "customer_id": "C0001", "product": "PL", "principal": "100000.00", "annual_rate": "13.5",
             "rate_type": "fixed", "tenure_months": 10, "emi": "10000.00", "disbursed_on": "2026-02-10",
             "first_due_date": "2026-03-05", "instalments": instalments(10, date(2026, 3, 5))},
        ],
        "payments": [{"loan_id": "PL-0107-4417", "paid_on": f"2026-{m:02d}-05", "amount": "10000.00", "mode": "NACH",
                      "utr": f"N{m}", "applied_to_n": m - 2} for m in range(3, 11)],
        "charges": [{"loan_id": "PL-0107-4417", "kind": "late_payment", "amount": "500.00", "gst": "90.00",
                     "levied_on": "2026-11-10", "status": "unpaid"}],
    }
    r = await client.post("/lms/import", json=body)
    assert r.status_code == 200, r.text
    return body
