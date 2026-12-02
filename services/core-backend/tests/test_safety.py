"""Scope, identity, gate and failure handling: the properties a bank's risk team asks about."""

from datetime import date

import httpx

from core_backend.identity.normalise import classify, mentions_dob_or_name, names_match, parse_dob
from core_backend.integrations.llm.base import Finished, LLMProvider, ProviderTurn, Started, TextDelta, ToolCall
from core_backend.integrations.llm.catalog import Catalog
from core_backend.config import Settings
from core_backend.runtime.gate import SAFE_LINE

from .conftest import PRIYA, Convo, cards_of, text_of, tools_of


class Scripted(LLMProvider):
    """A model that does whatever the test scripts, including forbidden things."""
    name, label = "stub", "scripted"

    def __init__(self, steps):
        self.steps, self.seen_tools = steps, []

    def available(self):
        return True

    def models(self):
        return ["stub-1"]

    def start(self, *, model, system, context, history, tools, effort):
        self.seen_tools.append(sorted(t.name for t in tools))
        steps = list(self.steps)

        class T(ProviderTurn):
            async def stream(self_inner):
                yield Started("scripted")
                kind, payload = steps.pop(0) if steps else ("text", "Done.")
                if kind == "text":
                    yield TextDelta(payload)
                else:
                    yield ToolCall("x1", payload[0], payload[1])
                yield Finished("end_turn")

            def add_tool_results(self_inner, results):
                self.last_results = results
        return T()

    async def complete_json(self, **_):
        raise NotImplementedError


def use(core, provider):
    core.state.runtime.catalog.providers["stub"] = provider


async def test_no_customer_tools_before_verification(client, core):
    p = Scripted([("tool", ("get_loan_summary", {"loan_id": "HL-0042-7781"})), ("text", "ok")])
    use(core, p)
    c = await Convo(client).start()
    ev = await c.say("next emi?")
    assert p.seen_tools[0] == ["verify_identity"]
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["denied"]
    assert "22,093" not in text_of(ev)


async def test_forged_call_for_another_customers_loan_is_not_found(client, core):
    c = await Convo(client).start()
    await c.say("hi")
    assert (await c.verify(PRIYA))["status"] == "matched"
    use(core, Scripted([("tool", ("quote_foreclosure", {"loan_id": "PL-0093-2290"})), ("text", "Sorry.")]))
    ev = await c.say("close PL-0093-2290")
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["not_found"]
    assert not cards_of(ev)


async def test_invented_figure_is_replaced_by_safe_line(client, core):
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    use(core, Scripted([("tool", ("get_loan_summary", {"loan_id": "HL-0042-7781"})),
                        ("text", "Your EMI is ₹22,093. You can close it for ₹15,00,000 today. Anything else?")]))
    ev = await c.say("emi and closing amount?")
    texts = [d["text"] for e, d in ev if e == "text"]
    assert texts == ["Your EMI is ₹22,093.", SAFE_LINE]
    assert ("notice", {"kind": "gate_refusal"}) in ev
    assert [d for e, d in ev if e == "done"][0]["gate_refusals"] == 1


async def test_invalid_arguments_are_rejected_by_schema(client, core):
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    use(core, Scripted([("tool", ("get_loan_summary", {"loan_id": "HL-0042-7781", "customer_id": "C0002"})), ("text", "ok")]))
    ev = await c.say("emi?")
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["invalid"]   # extra field: additionalProperties false


async def test_upstream_faults_give_honest_message(client, core, mock):
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    mock.state.faults["fault_rate"] = 1.0
    ev = await c.say("When is my next EMI on the home loan?")
    assert any(e == "notice" and d["kind"] == "tool_error" for e, d in ev)
    assert "couldn't reach our loan system" in text_of(ev)
    mock.state.faults["fault_rate"] = 0.0


async def test_reads_retry_then_succeed(core, mock):
    calls = {"n": 0}
    inner = httpx.ASGITransport(app=mock)

    class Flaky(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            calls["n"] += 1
            if calls["n"] <= 2:
                return httpx.Response(503, json={"error": {"code": "x", "message": "x"}})
            return await inner.handle_async_request(request)

    from core_backend.integrations.http import ServiceClient
    from core_backend.integrations.lms import LMSClient
    lms = LMSClient(ServiceClient("mock-enterprise", "http://mock", transport=Flaky()))
    loan = await lms.get_loan("HL-0042-7781")
    assert loan["emi"] == "22093.00" and calls["n"] == 3


async def test_turns_need_the_conversation_token(client):
    a, b = await Convo(client).start(), await Convo(client).start()
    r = await client.post("/v1/agent/turns", json={"conversation_id": a.id, "text": "hi"}, headers=b.h)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


async def test_catalogue_offers_only_providers_with_keys():
    base = dict(_env_file=None, anthropic_api_key=None, openai_api_key=None, gemini_api_key=None, deepseek_api_key=None, aws_region=None)
    assert [p["provider"] for p in Catalog(Settings(**base)).offered()] == ["stub"]
    both = Catalog(Settings(**(base | {"openai_api_key": "k", "deepseek_api_key": "d"})))
    assert [p["provider"] for p in both.offered()] == ["openai", "stub"]          # DeepSeek is not offered for turns
    assert both.offered()[0]["models"] == ["gpt-4o-mini"]                         # and OpenAI offers gpt-4o-mini only
    assert both.reasoning().as_dict() == {"provider": "deepseek", "model": "deepseek-flash", "effort": "high"}
    assert Catalog(Settings(**base)).reasoning() is None
    assert Catalog(Settings(**(base | {"openai_api_key": "k"}))).default("chat").as_dict() == \
        {"provider": "openai", "model": "gpt-4o-mini", "effort": None}


def test_openai_effort_and_temperature_rules():
    from core_backend.integrations.llm.openai import reasoning_effort, takes_reasoning_effort
    assert not takes_reasoning_effort("gpt-4o-mini") and reasoning_effort("gpt-4o-mini", "low") is None
    assert reasoning_effort("gpt-5.4-mini", None) == "none" and reasoning_effort("gpt-5-mini", None) == "minimal"
    assert reasoning_effort("gpt-5", None) == "minimal" and reasoning_effort("gpt-5-mini", "medium") == "medium"
    assert not takes_reasoning_effort("gpt-5-chat-latest")


def test_identifier_classification():
    assert classify("hl 0042 7781") == ("loan_number", "HL-0042-7781")
    assert classify("+91 98200 41210") == ("mobile", "9820041210")
    assert classify("09820041210") == ("mobile", "9820041210")
    assert classify("Priya.Sharma@Example.com") == ("email", "priya.sharma@example.com")
    assert classify("12345") is None
    assert classify("H L 0 0 4 2, 7 7 8 1") == ("loan_number", "HL-0042-7781")   # spoken digit by digit
    assert classify("9 8 2 0 0 4 1 2 1 0") == ("mobile", "9820041210")
    assert classify("(982) 004-1210.") == ("mobile", "9820041210")


def test_dob_formats_and_name_normalising():
    for s in ("1989-08-14", "14/08/1989", "14-08-1989", "14 Aug 1989", "14th August 1989", "August 14, 1989"):
        assert parse_dob(s) == date(1989, 8, 14), s
    assert parse_dob("31/02/1990") is None
    assert parse_dob("the 08/14/1989") == date(1989, 8, 14)          # speech-to-text writes dates US-style
    assert parse_dob("the 08/14/1989.") == date(1989, 8, 14)         # with the full stop it adds
    assert parse_dob("My date of birth is the 14th of August 19 89.") == date(1989, 8, 14)   # numerals mode
    assert parse_dob("the 5th of August 19 90") == date(1990, 8, 5)
    assert parse_dob("August 14, 1989.") == date(1989, 8, 14)
    assert parse_dob("03/02/1992") == date(1992, 2, 3)               # ambiguous: day first, as in India
    assert names_match("Shri R. K. Sharma", "r k sharma")
    assert names_match("Rakesh Kumar Sharma", "Rakesh Sharma")
    assert names_match("late mr rakesh sharma", "Rakesh Sharma")
    assert not names_match("Mahesh Sharma", "Rakesh Sharma")
    assert mentions_dob_or_name("dob 14/08/1989", date(1989, 8, 14), None)
    assert mentions_dob_or_name("my father is Rakesh Sharma", None, "Rakesh Sharma")
    assert not mentions_dob_or_name("When is my next EMI?", date(1989, 8, 14), "Rakesh Sharma")


async def test_idle_verification_expires(client, core):
    from datetime import timedelta
    from sqlalchemy import update
    from core_backend.clock import now
    from core_backend.models import Conversation
    c = await Convo(client).start()
    await c.say("hi")
    await c.verify(PRIYA)
    async with core.state.runtime.sessionmaker() as s:
        await s.execute(update(Conversation).where(Conversation.id == c.id).values(last_activity_at=now() - timedelta(minutes=16)))
        await s.commit()
    ev = await c.say("When is my next EMI on the home loan?")
    assert tools_of(ev) == [] and [x["kind"] for x in cards_of(ev)] == ["identity"]


async def test_turn_spans_are_recorded(client, core):
    c = await Convo(client).start()
    await c.say("When is my next EMI on the home loan?")
    await c.verify(PRIYA)
    ev = await c.say(event="verified")
    trace_id = [d for e, d in ev if e == "turn"][0]["trace_id"]
    await core.state.span_writer.flush_all()
    from .conftest import admin_token
    h = await admin_token(client)
    spans = (await client.get(f"/v1/admin/traces/{trace_id}", headers=h)).json()["spans"]
    names = {s["name"] for s in spans}
    assert {"POST /v1/agent/turns", "agent.turn", "llm.call", "tool get_loan_summary"} <= names
    assert any(n.startswith("mock-enterprise GET /lms/loans/{id}") for n in names)
    assert any(n.startswith("db ") for n in names)


async def test_collections_amounts_come_from_the_record_not_the_model(client, core):
    from .conftest import RAHUL
    c = await Convo(client, "collections").start()
    await c.say("hi")
    assert (await c.verify(RAHUL))["status"] == "matched"
    use(core, Scripted([("tool", ("record_promise_to_pay", {"loan_id": "PL-0093-2290", "ptp_date": "2026-12-01",
                                                           "amount": "22093", "delay_reason": "salary"})), ("text", "ok")]))
    ev = await c.say("I can pay on 1 December")
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["refused"]          # an invented amount is refused
    use(core, Scripted([("tool", ("record_promise_to_pay", {"loan_id": "PL-0093-2290", "ptp_date": "2026-12-01",
                                                           "delay_reason": "salary"})), ("text", "Noted ₹10,287 on 1 Dec 2026.")]))
    ev = await c.say("I can pay on 1 December")
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["ok"] and "₹10,287" in text_of(ev)   # derived


async def test_email_cannot_be_sent_before_the_address_is_read_back(client, core):
    c = await Convo(client, channel="voice").start()
    await c.say("hi")
    await c.verify(PRIYA)
    use(core, Scripted([("tool", ("email_document", {"document": "foreclosure", "loan_id": "HL-0042-7781", "confirmed": True})),
                        ("text", "ok")]))
    ev = await c.say("email it")
    assert [d["status"] for e, d in ev if e == "tool_finished"] == ["refused"]
