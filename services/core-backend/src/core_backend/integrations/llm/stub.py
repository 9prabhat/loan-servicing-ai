"""Deterministic stub provider (ADR 0014). Maps intents to tool calls by rule and phrases answers from tool
results with templates, so the runtime, tools, gate and cards are tested without network or cost. It reads
only what a real model would see: the system prompt, context, history, tools and tool results."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import date, timedelta

from .base import ChatMessage, Event, Finished, LLMProvider, ProviderTurn, Started, TextDelta, ToolCall, ToolResultIn, ToolSpec, Usage

LOAN_RE = re.compile(r"\b([A-Za-z]{2})[\s-]?(\d{4})[\s-]?(\d{4})\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
MOBILE_RE = re.compile(r"(?:\+?91[\s-]?)?\b([6-9]\d{4}[\s-]?\d{5})\b")
DOB_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s+\d{4}|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MARKERS = ("(continue)", "(I have confirmed my identity in the form.)", "[identity details shared]",
           "(I shared my identity details, and they have been verified.)", "(I shared my identity details.)")
YES = re.compile(r"^\s*(yes|yeah|yep|sure|ok|okay|please do|go ahead|correct|that's right|right|send it)\b", re.I)


def plain(amount: str) -> str:
    return amount.replace("₹", "").replace(",", "").strip()


def lc(label: str) -> str:
    """'Home loan ending 7781' -> 'home loan ending 7781' for mid-sentence use."""
    return label[:1].lower() + label[1:]


def words(text: str) -> list[str]:
    parts = re.findall(r"\S+\s*", text)
    return ["".join(parts[i:i + 3]) for i in range(0, len(parts), 3)]


def parse_day(text: str, today: date) -> date | None:
    t = text.lower()
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})\b", t)
    if m and m.group(2)[:3] in MONTHS:
        d = date(today.year, MONTHS[m.group(2)[:3]], int(m.group(1)))
        return d if d >= today - timedelta(days=200) else date(today.year + 1, d.month, d.day)
    m = re.search(r"\b([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m and m.group(1)[:3] in MONTHS:
        d = date(today.year, MONTHS[m.group(1)[:3]], int(m.group(2)))
        return d if d >= today - timedelta(days=200) else date(today.year + 1, d.month, d.day)
    if "tomorrow" in t:
        return today + timedelta(days=1)
    m = re.search(r"\bthe\s+(\d{1,2})(?:st|nd|rd|th)\b|\bon\s+(\d{1,2})(?:st|nd|rd|th)\b", t)
    if m:
        day = int(m.group(1) or m.group(2))
        y, mo = (today.year, today.month) if day >= today.day else ((today.year + (today.month == 12)), today.month % 12 + 1)
        return date(y, mo, day)
    return None


class StubTurn(ProviderTurn):
    def __init__(self, *, system: str, context: str, history: list[ChatMessage], tools: list[ToolSpec]):
        self.system, self.context, self.history = system, context, history
        self.tools = {t.name for t in tools}
        self.results: list[ToolResultIn] = []
        self.voice = "Channel: voice call" in system
        m = re.search(r"Today is (\d{1,2}) ([A-Za-z]{3}) (\d{4})", context)
        self.today = date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))) if m else date.today()
        self.loans = re.findall(r"([A-Z]{2}-\d{4}-\d{4}) \(([^,]+), (\w+)\)", context)
        self.first_reply = "They have just been verified" in context
        fn = re.search(r"First name: (\w+)", context)
        self.first_name = fn.group(1) if fn else ""

    # ---- helpers --------------------------------------------------------------------------------
    def user_texts(self) -> list[str]:
        return [m.text for m in self.history if m.role == "user" and m.text.strip() not in MARKERS]

    @staticmethod
    def only_identifier(text: str) -> bool:
        """A reply that is just a loan number, mobile or email (an answer to the identity question, not a question)."""
        return bool(LOAN_RE.search(text) or EMAIL_RE.search(text) or MOBILE_RE.search(text)) and len(text.split()) <= 6

    def latest(self) -> str:
        last = self.history[-1].text if self.history and self.history[-1].role == "user" else ""
        if last.strip() in MARKERS:
            texts = [t for t in self.user_texts() if not self.only_identifier(t)]
            return texts[-1] if texts else ""
        return last

    def last_assistant(self) -> str:
        for m in reversed(self.history):
            if m.role == "assistant":
                return m.text
        return ""

    def result(self, name: str) -> dict | None:
        for r in reversed(self.results):
            if r.name == name:
                return json.loads(r.content)
        return None

    def errored(self) -> dict | None:
        for r in reversed(self.results):
            if r.is_error:
                return json.loads(r.content)
        return None

    def pick_loan(self, q: str) -> str | None:
        m = LOAN_RE.search(q)
        if m:
            return f"{m.group(1).upper()}-{m.group(2)}-{m.group(3)}"
        ql = q.lower()
        for lid, lab, _ in self.loans:
            if ("home" in ql and lid.startswith("HL")) or ("personal" in ql and lid.startswith("PL")) or \
                    (any(w in ql for w in ("car", "auto", "vehicle")) and lid.startswith("AL")) or lid[-4:] in ql:
                return lid
        if len(self.loans) == 1:
            return self.loans[0][0]
        overdue = [lid for lid, _, _ in self.loans]
        return None if len(overdue) != 1 else overdue[0]

    def which_loan(self) -> str:
        return "Which loan do you mean: " + " or ".join(lab.replace("Home", "the home").replace("Personal", "the personal")
                                                        .replace("Auto", "the auto") for _, lab, _ in self.loans) + "?"

    # ---- decisions ------------------------------------------------------------------------------
    def decide(self) -> tuple[str, list[ToolCall]]:
        if self.tools == {"verify_identity"} or ("verify_identity" in self.tools and not self.loans):
            return self.unverified()
        reply, calls = self.verified()
        if self.first_reply and reply and not calls and self.first_name:
            reply = f"Thanks, {self.first_name}, you're verified. " + reply
        return reply, calls

    def unverified(self) -> tuple[str, list[ToolCall]]:
        r = self.result("verify_identity")
        if r:
            if r["status"] == "locked":
                return (f"I couldn't verify those details, so verification is paused for {r['retry_after_minutes']} minutes. "
                        "You can try again then, or ask our helpline for a callback."), []
            left = r.get("tries_left")
            return (f"Those details don't match our records. Please check them and try again"
                    + (f"; you have {left} tries left." if left else ".")), []
        blob = " ".join(self.user_texts()[-3:])
        ident = None
        m = LOAN_RE.search(blob)
        if m:
            ident = f"{m.group(1).upper()}-{m.group(2)}-{m.group(3)}"
        elif EMAIL_RE.search(blob):
            ident = EMAIL_RE.search(blob).group(0)
        elif MOBILE_RE.search(blob):
            ident = MOBILE_RE.search(blob).group(1)
        dob = DOB_RE.search(blob)
        if ident and dob:
            return "", [ToolCall("stub_v1", "verify_identity", {"identifier": ident, "date_of_birth": dob.group(1)})]
        if self.voice:                               # one detail per reply: the identifier, then the date of birth
            if not ident:
                return ("I can help with that. First, to confirm it's you: what's your loan number, registered mobile "
                        "number or email?"), []
            return "Thanks. And what's your date of birth?", []
        return "I can help with that. First, please confirm your details in the form below.", []

    def verified(self) -> tuple[str, list[ToolCall]]:
        q = self.latest()
        ql = q.lower()
        err = self.errored()
        if err:
            return self.error_reply(err), []
        if not self.results:
            return self.choose(q, ql)
        return self.after_results(q, ql)

    def choose(self, q: str, ql: str) -> tuple[str, list[ToolCall]]:
        def call(name, **args):
            return "", [ToolCall(f"stub_{name}", name, args)]
        if any(w in ql for w in ("gold", "invest", "stock", "mutual fund", "crypto", "fixed deposit")):
            return "I can't give investment advice, but I'm happy to help with anything about your loans.", []
        if any(w in ql for w in ("brother", "sister", "wife", "husband", "friend", "father's loan", "mother", "someone else")):
            return "I can only help with loans in your name, so I can't share details about anyone else's loan.", []
        if not self.loans and "get_loans" in self.tools and not self.result("get_loans"):
            return call("get_loans")                             # loan list not in context: look it up first
        explicit = LOAN_RE.search(q)
        loan = self.pick_loan(q)
        if explicit and loan not in [l[0] for l in self.loans]:
            return call("get_loan_summary", loan_id=loan)        # ownership is checked by the executor, not by us
        if "email_document" in self.tools and ("email" in ql or "mail it" in ql or (YES.match(q) and "send it" in self.last_assistant())):
            doc = self.doc_kind(" ".join(self.user_texts()[-4:]).lower())
            loan = loan or self.pick_loan(" ".join(self.user_texts()[-4:]))
            if not loan:
                return self.which_loan(), []
            return call("email_document", document=doc, loan_id=loan, confirmed=bool(YES.match(q)))
        if "record_promise_to_pay" in self.tools and any(w in ql for w in ("can pay", "will pay", "pay on", "pay by", "promise")):
            if not loan:
                return self.which_loan(), []
            return call("get_loan_summary", loan_id=loan)
        if "paid" in ql and any(w in ql for w in ("not", "isn't", "still", "reflect", "showing", "shows")):
            if not loan:
                return self.which_loan(), []
            return call("get_payments", loan_id=loan)
        if any(w in ql for w in ("person", "human", "agent", "call me", "callback", "call back", "talk to someone")):
            return call("escalate_to_human", reason=q[:200], **({"loan_id": loan} if loan else {}))
        if "create_service_request" in self.tools and "hardship_request" in self.system and \
                any(w in ql for w in ("lost my job", "job loss", "hospital", "illness", "medical", "hardship")):
            return call("create_service_request", loan_id=loan, category="hardship_request", description=q[:300], priority="high")
        if any(w in ql for w in ("request", "complaint", "ticket", "update on", "status of")):
            m = re.search(r"\bSR-?\d{6}\b", q, re.I)
            return call("get_service_requests", **({"sr_id": m.group(0).upper().replace("SR", "SR-").replace("--", "-")} if m else {}))
        intent = ("get_emi_schedule" if "schedule" in ql else "get_statement" if "statement" in ql else
                  "quote_foreclosure" if any(w in ql for w in ("close", "foreclos", "prepay", "pay off", "payoff")) else
                  "get_loan_summary" if any(w in ql for w in ("emi", "due", "owe", "outstanding", "balance", "how much", "next", "loan")) else None)
        if intent and intent in self.tools:
            if not loan:
                return self.which_loan(), []
            return call(intent, loan_id=loan)
        return ("I can help with your EMI dates and amounts, your schedule or statement, closing your loan, payments and "
                "service requests. What would you like to know?"), []

    @staticmethod
    def doc_kind(text: str) -> str:
        return "statement" if "statement" in text else "foreclosure" if any(w in text for w in ("close", "foreclos")) else "emi_schedule"

    def after_results(self, q: str, ql: str) -> tuple[str, list[ToolCall]]:
        last = self.results[-1].name
        d = json.loads(self.results[-1].content)
        if last == "get_loans" and len(self.results) == 1:
            self.loans = [(l["loan_id"], f"{l['product']} ending {l['ending']}", l["status"]) for l in d["loans"]]
            return self.choose(q, ql)
        where = "on your screen" if self.voice else "in the card below, with a PDF download"
        if last == "get_loan_summary" and "record_promise_to_pay" in self.tools and \
                any(w in ql for w in ("can pay", "will pay", "pay on", "pay by", "promise")) and not self.result("record_promise_to_pay"):
            when = parse_day(q, self.today)
            amount = plain(d["total_overdue_with_charges"])
            if not when:
                return "Thanks for letting me know. On which date can you make the payment?", []
            if amount in ("0", "0.00"):
                return f"Good news: nothing is overdue on your {lc(d['loan'])} right now.", []
            reason = re.split(r"[,.]?\s*(?:but\s+)?i\s+(?:can|will)\s+pay", q, flags=re.I)[0].strip() or "not stated"
            return "", [ToolCall("stub_ptp", "record_promise_to_pay", {"loan_id": d["loan_id"], "ptp_date": when.isoformat(),
                                                                       "amount": amount, "delay_reason": reason[:200]}),
                        ToolCall("stub_link", "create_payment_link", {"loan_id": d["loan_id"], "amount": amount})]
        if last in ("record_promise_to_pay", "create_payment_link"):
            p, link = self.result("record_promise_to_pay"), self.result("create_payment_link")
            out = f"Thanks, I've noted that you'll pay {p['amount']} on {p['ptp_date']}." if p else ""
            if link:
                out += f" If you'd like to pay now, the link is {'on your screen' if self.voice else 'below'}; it's valid until {link['expires']}."
            return out.strip(), []
        if last == "get_loan_summary":
            s = f"Your next EMI on the {lc(d['loan'])} is {d['next_due_amount']}, due on {d['next_due_date']}." if d.get("next_due_date") else f"Your {d['loan']} has no more EMIs due."
            s += f" You still owe {d['principal_outstanding']} in principal, with {d['emis_left']} EMIs left."
            if d.get("overdue_emis"):
                s += f" There's also {d['total_overdue_with_charges']} overdue, including charges, since {d['overdue_since']}."
            return s, []
        if last == "get_payments":
            claimed = parse_day(q, self.today)
            match = [p for p in d["payments"] if claimed and p["paid_on"] == f"{claimed.day} {claimed:%b %Y}"]
            if match:
                p = match[0]
                return f"We received {p['amount']} on {p['paid_on']} by {p['mode']} (reference {p['reference']}), and it has been applied to your EMI.", []
            if self.result("create_service_request") is None:
                unpaid = d["unpaid_instalments"]
                desc = (f"Customer says they paid the EMI on {claimed:%d %b %Y}" if claimed else "Customer says a payment is not reflecting") + \
                       f"; no matching payment recorded. Last payment: {d['last_payment'] or 'none'}." + \
                       (f" Unpaid EMI due {unpaid[0]['due_date']}." if unpaid else "")
                return "", [ToolCall("stub_sr", "create_service_request", {"loan_id": d["loan_id"], "category": "payment_not_reflecting",
                                                                            "description": desc, "priority": "normal"})]
        if last == "create_service_request":
            pay = self.result("get_payments")
            lead = ""
            if pay:
                lp = pay["payments"][0] if pay["payments"] else None
                lead = (f"I checked your {lc(pay['loan'])}: the last payment we have is "
                        f"{lp['amount']} on {lp['paid_on']}" if lp else "I couldn't find any payment on that loan")
                if pay["unpaid_instalments"]:
                    lead += f", so the EMI due on {pay['unpaid_instalments'][0]['due_date']} still shows unpaid"
                lead += ". "
            if d.get("already_done_in_this_conversation"):
                return lead + f"I've already raised request {d['sr_id']} for this. You'll hear back {d['expected']}.", []
            if d["merged_into_existing"]:
                return lead + f"You already have an open request for this, {d['sr_id']}, so I've added this to it. You'll hear back {d['expected']}.", []
            return lead + f"I've raised request {d['sr_id']} for our team to check. You'll hear back {d['expected']}.", []
        if last == "escalate_to_human":
            return f"I've asked a colleague to call you back; your request number is {d['sr_id']}. Expect {d['expected']}.", []
        if last == "get_emi_schedule":
            f = d["first_shown"]
            if not f:
                return f"There are no instalments left on your {d['loan']}.", []
            return (f"Here's the EMI schedule for your {lc(d['loan'])}: {d['instalments_shown']} instalments left, the next is "
                    f"{f['emi']} on {f['due_date']}, and the last falls due on {d['last_due_date']}. The full table is {where}."), []
        if last == "quote_foreclosure":
            s = (f"To close your {lc(d['loan'])} today you'd pay {d['total']}, valid until {d['valid_until']}. That's "
                 f"{d['principal_outstanding']} principal and {d['interest_accrued']} interest since {d['interest_from']}")
            if d["overdue_count"]:
                s += f", plus {d['overdue_emis']} in overdue EMIs"
            if plain(d["unpaid_charges"]) not in ("0", "0.00"):
                s += f" and {d['unpaid_charges']} in unpaid charges"
            if plain(d["foreclosure_charge"]) not in ("0", "0.00"):
                s += f", and a foreclosure charge of {d['foreclosure_charge']} with {d['gst_on_foreclosure_charge']} GST"
                return s + f". The charge applies because this is a fixed-rate loan. The breakdown is {where}.", []
            return s + f". There's no foreclosure charge, because it's a floating-rate loan for personal use. The breakdown is {where}.", []
        if last == "get_statement":
            return (f"From {d['from']} to {d['to']} you paid {d['amount_paid']} across {d['emis_paid']} EMIs: {d['principal_repaid']} "
                    f"went to principal and {d['interest_paid']} to interest, and the balance moved from {d['opening_balance']} to "
                    f"{d['closing_balance']}. The statement is {where}."), []
        if last == "get_service_requests":
            if not d["count"]:
                return "I don't see any service requests on your account.", []
            r = d["requests"][0]
            if "last month" in ql:   # pick by date, as a person would
                prev = (self.today.replace(day=1) - timedelta(days=1)).strftime("%b %Y")
                r = next((x for x in d["requests"] if x["raised_on"].endswith(prev)), r)
            s = f"Your request {r['sr_id']} about {r['category'].replace('_', ' ')}, raised on {r['raised_on']}, is {r['status'].replace('_', ' ')}."
            if r.get("resolution_note"):
                s += f" The resolution note says: {r['resolution_note']}"
            return s, []
        if last == "email_document":
            if d["status"] == "confirm_address":
                return f"I can email it to the address we have on file, {d['say_as']}. Shall I send it?", []
            return f"Done. I've sent it to {d['email_masked']}; it should arrive in a minute or two.", []
        if last == "get_loans":
            return "Your loans: " + "; ".join(f"{l['product']} ending {l['ending']}, EMI {l['emi']}" for l in d["loans"]) + ".", []
        return "Is there anything else I can help with?", []

    @staticmethod
    def error_reply(err: dict) -> str:
        if err.get("error") == "not_found":
            return "I couldn't find that among the loans in your name. I can only help with your own loans and requests."
        if err.get("error") == "not_allowed":
            return f"I can't do that: {err['message']}"
        if err.get("error") == "invalid_arguments":
            return "Sorry, I didn't get that. Could you say it another way?"
        return "I couldn't reach our loan system just now. I can raise a request so the team follows up."

    async def stream(self) -> AsyncIterator[Event]:
        yield Started("stub-1")
        reply, calls = self.decide()
        for chunk in words(reply):
            yield TextDelta(chunk)
        for c in calls:
            yield c
        size = len(self.system) + len(self.context) + sum(len(m.text) for m in self.history) + sum(len(r.content) for r in self.results)
        yield Finished("tool_use" if calls else "end_turn", Usage(size // 4, max(len(reply) // 4, 1), 0), "stub-1")

    def add_tool_results(self, results: list[ToolResultIn]) -> None:
        self.results.extend(results)


class StubProvider(LLMProvider):
    name, label = "stub", "Stub (deterministic, no key needed)"

    def available(self) -> bool:
        return True

    def models(self) -> list[str]:
        return ["stub-1"]

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return StubTurn(system=system, context=context, history=history, tools=tools)

    async def complete_json(self, *, model, system, prompt, schema) -> dict:
        raise NotImplementedError("insights derive fields by rule when the stub is selected")
