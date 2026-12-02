"""Admin API: login, loans with the schedule built on save, payments, requests, conversations, insights,
metrics and model settings."""

from .conftest import PRIYA, Convo, admin_token, text_of


async def test_login_required(client):
    assert (await client.get("/v1/admin/loans")).status_code == 401
    assert (await client.post("/v1/admin/login", json={"username": "admin", "password": "nope"})).status_code == 401


async def test_add_loan_then_answer_in_chat_straight_away(client):
    h = await admin_token(client)
    prev = (await client.get("/v1/admin/loans/preview", headers=h, params={"principal": "500000", "annual_rate": "10.5",
                                                                          "tenure_months": 36, "first_due_date": "2026-12-05"})).json()
    assert prev["emi"] == "16251.00"
    r = await client.post("/v1/admin/loans", headers=h, json={
        "customer_id": "C0001", "loan_id": "AL-0500-1234", "product": "AL", "principal": "500000", "annual_rate": "10.5",
        "rate_type": "fixed", "tenure_months": 36, "disbursed_on": "2026-11-10", "first_due_date": "2026-12-05"})
    assert r.status_code == 201 and r.json()["instalments"] == 36
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    ev = await c.say("When is my next EMI on the car loan?")
    assert "₹16,251" in text_of(ev) and "5 Dec 2026" in text_of(ev)


async def test_csv_import_reports_row_errors(client):
    h = await admin_token(client)
    csv = ("customer_id,product,purpose,principal,annual_rate,rate_type,tenure_months,disbursed_on,first_due_date,loan_id\n"
           "C0003,PL,personal,100000,12,fixed,12,2026-10-01,2026-11-05,\n"
           "C0003,XX,personal,100000,12,fixed,12,2026-10-01,2026-11-05,\n")
    r = (await client.post("/v1/admin/loans/import", headers=h | {"Content-Type": "text/csv"}, content=csv)).json()
    assert len(r["created"]) == 1 and r["errors"][0]["row"] == 3


async def test_record_payment_applies_to_oldest_unpaid(client):
    h = await admin_token(client)
    r = await client.post("/v1/admin/loans/PL-0107-4417/payments", headers=h,
                          json={"paid_on": "2026-11-27", "amount": "10181.00", "mode": "UPI"})
    assert r.status_code == 201 and r.json()["applied_to_n"] == 18
    loan = (await client.get("/v1/admin/loans/PL-0107-4417", headers=h)).json()
    assert loan["position"]["overdue_count"] == 0


async def test_service_request_workflow_and_audit(client):
    h = await admin_token(client)
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    await c.say("I paid my personal loan EMI on 5 Nov but it still shows due.")
    items = (await client.get("/v1/admin/service-requests", headers=h, params={"status": "open", "customer_id": "C0001"})).json()["items"]
    sr = items[0]
    assert sr["category"] == "payment_not_reflecting" and sr["created_via"] == "chat"
    r = await client.patch(f"/v1/admin/service-requests/{sr['sr_id']}", headers=h, json={"status": "assigned", "note": "Checking NACH file"})
    assert r.json()["status"] == "assigned"
    assert (await client.patch(f"/v1/admin/service-requests/{sr['sr_id']}", headers=h, json={"status": "closed"})).status_code == 409
    audit = (await client.get("/v1/admin/audit", headers=h)).json()["items"]
    assert {"create_service_request", "service_request.update"} <= {a["action"] for a in audit}


async def test_conversation_detail_insights_and_metrics(client, core):
    h = await admin_token(client)
    c = await Convo(client).start()
    await c.say("When is my next EMI on the home loan?")
    await c.verify(PRIYA | {"date_of_birth": "1990-01-01"})
    await c.verify(PRIYA)
    await c.say(event="verified")
    await c.say("Thanks, that's helpful")
    await client.post(f"/v1/conversations/{c.id}/feedback", headers=c.h, json={"csat": 5, "comment": "quick"})
    await client.post(f"/v1/conversations/{c.id}/end", headers=c.h)
    await core.state.jobs.stop()
    d = (await client.get(f"/v1/admin/conversations/{c.id}", headers=h)).json()
    assert [x["outcome"] for x in d["identity_checks"]] == ["mismatch", "matched"]
    assert d["insights"]["resolution"] == "resolved" and d["insights"]["csat"] == 5
    assert d["insights"]["intents"] == ["emi_and_balance"] and d["insights"]["sentiment_end"] == "positive"
    assert d["tool_calls"][0]["args"]["loan_id"].endswith("7781") and "0042" not in d["tool_calls"][0]["args"]["loan_id"]
    await core.state.span_writer.flush_all()
    rows = (await client.get("/v1/admin/metrics/latency", headers=h, params={"group": "tool"})).json()["rows"]
    assert any(r["key"] == "tool get_loan_summary" and r["p50"] is not None for r in rows)
    summary = (await client.get("/v1/admin/metrics/summary", headers=h)).json()
    assert summary["turns"] >= 3 and summary["gate_refusals"] == 0


async def test_model_settings(client):
    h = await admin_token(client)
    m = (await client.get("/v1/admin/models", headers=h)).json()
    assert [p["provider"] for p in m["offered"]] == ["stub"]
    bad = await client.put("/v1/admin/models", headers=h, json={"channel": "voice", "provider": "anthropic", "model": "claude-opus-5-5"})
    assert bad.status_code == 400
    ok = await client.put("/v1/admin/models", headers=h, json={"channel": "voice", "provider": "stub", "model": "stub-1"})
    assert ok.status_code == 200
    t = (await client.post("/v1/admin/models/test", headers=h, json={"provider": "stub", "model": "stub-1"})).json()
    assert t["ok"] is True


async def test_insights_use_the_reasoning_model_when_configured(client, core):
    from core_backend.integrations.llm.base import LLMProvider

    class FakeDeepSeek(LLMProvider):
        name, label, turns = "deepseek", "fake", False

        def available(self):
            return True

        def models(self):
            return ["deepseek-flash"]

        def start(self, **_):
            raise AssertionError("never used for turns")

        async def complete_json(self, *, model, system, prompt, schema):
            assert "Transcript:" in prompt and schema["required"]
            return {"summary": "Asked for the next EMI; answered.", "intents": ["emi_and_balance"], "sentiment_start": "neutral",
                    "sentiment_end": "positive", "resolution": "resolved", "csat": None, "feedback": None, "workflow_fields": {}}

    core.state.runtime.catalog.providers["deepseek"] = FakeDeepSeek()
    core.state.runtime.catalog.settings.deepseek_api_key = "x"
    c = await Convo(client).start()
    await c.say("When is my next EMI on the home loan?")
    await c.verify(PRIYA)
    await c.say(event="verified")
    from core_backend.insights.service import generate
    await generate(core.state.runtime, c.id)
    d = (await client.get(f"/v1/admin/conversations/{c.id}", headers=await admin_token(client))).json()
    assert d["insights"]["generated_by"] == "deepseek/deepseek-flash" and d["insights"]["summary"].startswith("Asked")


async def test_loan_page_has_terms_closure_customer_and_crm_records(client):
    from decimal import Decimal
    h = await admin_token(client)
    loan = (await client.get("/v1/admin/loans/HL-0042-7781", headers=h)).json()
    terms, closure, c = loan["terms"], loan["closure"], loan["customer"]
    assert terms["last_due_date"] == loan["schedule"][-1]["due_date"]
    assert Decimal(terms["total_payable"]) == Decimal(loan["principal"]) + Decimal(terms["total_interest"])
    assert Decimal(closure["total"]) >= Decimal(loan["position"]["principal_outstanding"]) and closure["charge_reason"]
    assert c["customer_id"] == "C0001" and c["name"] == "Priya Sharma"
    assert [x["loan_id"] for x in c["other_loans"]] == ["PL-0107-4417"]
    assert "SR-482913" in [s["sr_id"] for s in loan["service_requests"]] and loan["promises_to_pay"] == []


async def test_customer_fields_are_masked_and_each_reveal_is_audited(client):
    h = await admin_token(client)
    loan = (await client.get("/v1/admin/loans/HL-0042-7781", headers=h)).json()
    cust = (await client.get("/v1/admin/customers/C0001", headers=h)).json()
    listed = (await client.get("/v1/admin/customers", headers=h, params={"q": "Priya"})).json()["items"][0]
    for body in (str(loan), str(cust), str(listed)):
        assert "9820041210" not in body and "priya.sharma@example.com" not in body
        assert "1989-08-14" not in body and "Rakesh" not in body
    assert loan["customer"]["mobile"].endswith("1210") and loan["customer"]["dob"] == "••••••"
    r = await client.post("/v1/admin/customers/C0001/reveal", headers=h, json={"field": "father_name"})
    assert r.json() == {"field": "father_name", "value": "Rakesh Sharma"}
    assert (await client.post("/v1/admin/customers/C0001/reveal", headers=h, json={"field": "name"})).status_code in (400, 422)
    audit = (await client.get("/v1/admin/audit", headers=h)).json()["items"]
    assert [(a["action"], a["target"], a["detail"]) for a in audit if a["action"] == "customer.reveal"] == [
        ("customer.reveal", "C0001", {"field": "father_name"})]


async def test_loan_page_still_loads_when_the_crm_is_down(client, core):
    from core_backend.integrations.http import UpstreamError

    async def down(**_):
        raise UpstreamError("crm", "unreachable")
    crm = core.state.runtime.clients.crm
    crm.list_service_requests = crm.list_promises_to_pay = down
    r = await client.get("/v1/admin/loans/HL-0042-7781", headers=await admin_token(client))
    assert r.status_code == 200 and r.json()["service_requests"] is None and r.json()["promises_to_pay"] is None


async def test_customer_page_lists_each_loan_with_its_position_and_totals(client):
    from decimal import Decimal
    h = await admin_token(client)
    assert (await client.get("/v1/admin/customers", headers=h, params={"q": "Priya"})).json()["items"][0]["loan_count"] == 2
    c = (await client.get("/v1/admin/customers/C0001", headers=h)).json()
    assert sorted(x["loan_id"] for x in c["loans"]) == ["HL-0042-7781", "PL-0107-4417"]
    for x in c["loans"]:
        assert x["position"] == (await client.get(f"/v1/admin/loans/{x['loan_id']}", headers=h)).json()["position"]
    t = c["totals"]
    assert Decimal(t["principal_outstanding"]) == sum(Decimal(x["position"]["principal_outstanding"]) for x in c["loans"])
    assert Decimal(t["monthly_emi"]) == sum(Decimal(x["emi"]) for x in c["loans"]) and t["overdue_count"] >= 1
    assert "SR-482913" in [s["sr_id"] for s in c["service_requests"]]
    assert t["open_requests"] == sum(s["status"] not in ("resolved", "closed") for s in c["service_requests"])
    assert (await client.get("/v1/admin/customers/C9999", headers=h)).status_code == 404


async def test_conversations_filter_by_customer(client):
    h = await admin_token(client)
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    mine = (await client.get("/v1/admin/conversations", headers=h, params={"customer_id": "C0001"})).json()["items"]
    others = (await client.get("/v1/admin/conversations", headers=h, params={"customer_id": "C0002"})).json()["items"]
    assert [x["conversation_id"] for x in mine] == [c.id] and others == []
