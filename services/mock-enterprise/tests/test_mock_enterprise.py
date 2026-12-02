"""mock-enterprise behaves like a system of record: lookups, derived status, payment application,
idempotent and merged service requests, payment links, injected faults."""

import pytest


async def test_identity_lookup_by_each_identifier(client, seeded):
    for params in ({"loan_number": "pl-0107-4417"}, {"mobile": "9820041210"}, {"email": "PRIYA.SHARMA@example.com"}):
        r = await client.get("/lms/customers/lookup", params=params)
        assert r.status_code == 200 and r.json()["customer_id"] == "C0001"
        assert r.json()["dob"] == "1989-08-14" and r.json()["father_name"] == "Rakesh Sharma"
    r = await client.get("/lms/customers/lookup", params={"mobile": "9000000000"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


async def test_customer_reads_hide_verification_fields(client, seeded):
    r = await client.get("/lms/customers/C0001")
    assert "dob" not in r.json() and "father_name" not in r.json()
    listing = (await client.get("/lms/customers", params={"q": "verma"})).json()
    assert listing["total"] == 1 and "dob" not in listing["items"][0]
    for c in (await client.get("/lms/customers")).json()["items"]:
        loans = (await client.get("/lms/loans", params={"customer_id": c["customer_id"]})).json()["total"]
        assert c["loan_count"] == loans


async def test_schedule_status_is_derived_on_read(client, seeded):
    rows = (await client.get("/lms/loans/PL-0107-4417/schedule")).json()["instalments"]
    status = {r["n"]: r["status"] for r in rows}
    assert status[8] == "paid" and rows[7]["paid_on"] == "2026-10-05"
    assert status[9] == "overdue"      # due 5 Nov, unpaid, today is 27 Nov
    assert status[10] == "due"         # due 5 Dec


async def test_payment_applies_to_oldest_unpaid_instalment(client, seeded):
    r = await client.post("/lms/loans/PL-0107-4417/payments", json={"paid_on": "2026-11-27", "amount": "10000", "mode": "UPI"})
    assert r.status_code == 201 and r.json()["applied_to_n"] == 9
    part = await client.post("/lms/loans/PL-0107-4417/payments", json={"paid_on": "2026-11-27", "amount": "2000", "mode": "UPI"})
    assert part.json()["applied_to_n"] is None   # part payment: recorded, not applied
    rows = (await client.get("/lms/loans/PL-0107-4417/schedule")).json()["instalments"]
    assert rows[8]["status"] == "paid" and rows[9]["status"] == "due"


async def test_unknown_loan_is_404(client, seeded):
    r = await client.get("/lms/loans/PL-9999-0000/schedule")
    assert r.status_code == 404


async def test_service_request_idempotency_and_merge(client, seeded):
    body = {"customer_id": "C0001", "loan_id": "PL-0107-4417", "category": "payment_not_reflecting",
            "description": "Paid 5 Nov EMI by UPI, still shows due."}
    r1 = await client.post("/crm/service-requests", json=body, headers={"Idempotency-Key": "k1"})
    assert r1.status_code == 200 and r1.json()["outcome"] == "created"
    r2 = await client.post("/crm/service-requests", json=body, headers={"Idempotency-Key": "k1"})
    assert r2.json()["outcome"] == "replayed" and r2.json()["sr_id"] == r1.json()["sr_id"]
    r3 = await client.post("/crm/service-requests", json=body | {"description": "again"}, headers={"Idempotency-Key": "k2"})
    assert r3.json()["outcome"] == "merged" and r3.json()["sr_id"] == r1.json()["sr_id"]
    r4 = await client.post("/crm/service-requests", json=body, headers={"Idempotency-Key": "k2"})
    assert r4.json()["outcome"] == "replayed"
    detail = (await client.get(f"/crm/service-requests/{r1.json()['sr_id']}")).json()
    assert len(detail["events"]) == 2 and detail["sla_hours"] == 48
    missing_key = await client.post("/crm/service-requests", json=body)
    assert missing_key.status_code == 400


async def test_service_request_lifecycle(client, seeded):
    sr = (await client.post("/crm/service-requests", headers={"Idempotency-Key": "k9"},
                            json={"customer_id": "C0001", "loan_id": "PL-0107-4417", "category": "noc_request",
                                  "description": "NOC please"})).json()
    bad = await client.patch(f"/crm/service-requests/{sr['sr_id']}", json={"status": "closed"})
    assert bad.status_code == 409
    for st in ("assigned", "in_progress"):
        assert (await client.patch(f"/crm/service-requests/{sr['sr_id']}", json={"status": st})).status_code == 200
    done = (await client.patch(f"/crm/service-requests/{sr['sr_id']}",
                               json={"status": "resolved", "note": "NOC issued and emailed."})).json()
    assert done["status"] == "resolved" and done["resolution_note"] == "NOC issued and emailed."
    assert [e["to_status"] for e in done["events"]] == ["new", "assigned", "in_progress", "resolved"]
    opened = (await client.get("/crm/service-requests", params={"customer_id": "C0001", "status": "open"})).json()
    assert opened["total"] == 0


async def test_payment_link_and_pay_page_record_payment(client, seeded):
    body = {"loan_id": "PL-0107-4417", "amount": "10590.00"}
    l1 = (await client.post("/payments/links", json=body, headers={"Idempotency-Key": "p1"})).json()
    l2 = (await client.post("/payments/links", json=body, headers={"Idempotency-Key": "p2"})).json()
    assert l1["outcome"] == "created" and l2["outcome"] == "existing" and l1["link_id"] == l2["link_id"]
    assert l1["url"] == f"http://pay.test/pay/{l1['link_id']}"
    page = await client.get(f"/pay/{l1['link_id']}")
    assert "10590.00" in page.text and "<form" in page.text
    paid = await client.post(f"/pay/{l1['link_id']}")
    assert "Paid" in paid.text
    assert (await client.get(f"/payments/links/{l1['link_id']}")).json()["status"] == "paid"
    pays = (await client.get("/lms/loans/PL-0107-4417/payments")).json()["payments"]
    assert pays[0]["mode"] == "LINK" and pays[0]["applied_to_n"] == 9


async def test_promise_to_pay_is_idempotent(client, seeded):
    body = {"customer_id": "C0002", "loan_id": "PL-0107-4417", "ptp_date": "2026-12-01", "amount": "10590.00",
            "delay_reason": "salary delayed"}
    a = (await client.post("/crm/promises-to-pay", json=body, headers={"Idempotency-Key": "t1"})).json()
    b = (await client.post("/crm/promises-to-pay", json=body, headers={"Idempotency-Key": "t1"})).json()
    assert a["id"] == b["id"] and b["outcome"] == "replayed"


async def test_injected_faults_and_exemptions(client, app, seeded):
    await client.put("/mock/config", json={"fault_rate": 1.0})
    r = await client.get("/lms/loans/PL-0107-4417")
    assert r.status_code == 503 and r.json()["error"]["code"] == "upstream_fault"
    assert (await client.get("/health")).status_code == 200
    assert (await client.post("/lms/import", json={})).status_code == 200


async def test_validation_errors_use_the_error_format(client, seeded):
    r = await client.post("/lms/customers", json={"name": "X", "mobile": "123", "dob": "1990-01-01", "father_name": "Y Z"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"
