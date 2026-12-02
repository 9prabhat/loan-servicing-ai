"""Conversation insights: summary, intents, sentiment at start and end, resolution, CSAT, feedback and the
workflow's own fields. One structured-output call to the selected model; derived by rule with the stub or
if the call fails. Never on the reply path."""

from __future__ import annotations

import logging
import re

from sqlalchemy import select

from ..clock import now
from ..models import Conversation, ConversationInsight, Message, ToolCall, Turn

log = logging.getLogger(__name__)
INTENT = {"get_loan_summary": "emi_and_balance", "get_emi_schedule": "emi_schedule", "quote_foreclosure": "foreclosure",
          "get_statement": "statement", "get_payments": "payment_status", "get_service_requests": "request_status",
          "create_service_request": "raise_request", "escalate_to_human": "talk_to_person", "email_document": "email_document",
          "record_promise_to_pay": "promise_to_pay", "create_payment_link": "pay_now"}
NEG = re.compile(r"\b(not showing|isn't|still|wrong|why|complain|angry|frustrat|delayed|bounce|charged|problem|issue|lost my job)\b", re.I)
POS = re.compile(r"\b(thanks|thank you|great|perfect|helpful|got it|ok thanks|awesome)\b", re.I)


def schema(fields: dict[str, str]) -> dict:
    return {"type": "object", "additionalProperties": False,
            "required": ["summary", "intents", "sentiment_start", "sentiment_end", "resolution", "csat", "feedback", "workflow_fields"],
            "properties": {
                "summary": {"type": "string", "description": "Two sentences: what the customer wanted and what happened."},
                "intents": {"type": "array", "items": {"type": "string"}},
                "sentiment_start": {"type": "string", "enum": ["positive", "neutral", "negative"]},
                "sentiment_end": {"type": "string", "enum": ["positive", "neutral", "negative"]},
                "resolution": {"type": "string", "enum": ["resolved", "request_raised", "escalated", "unresolved", "abandoned"]},
                "csat": {"type": ["integer", "null"], "description": "1-5 only if the customer gave a rating"},
                "feedback": {"type": ["string", "null"]},
                "workflow_fields": {"type": "object", "additionalProperties": False, "required": list(fields),
                                    "properties": {k: {"type": ["string", "null"], "description": v} for k, v in fields.items()}}}}


def by_rule(conv: Conversation, msgs: list[Message], calls: list[ToolCall], fields: dict[str, str]) -> dict:
    users = [m.text for m in msgs if m.role == "user" and not m.redacted]
    ok = [c for c in calls if c.status in ("ok", "replayed")]
    names = [c.tool for c in ok]
    intents = list(dict.fromkeys(INTENT[n] for n in names if n in INTENT))
    if "escalate_to_human" in names:
        resolution = "escalated"
    elif "create_service_request" in names or "record_promise_to_pay" in names:
        resolution = "request_raised"
    elif conv.customer_ref is None:
        resolution = "abandoned"
    elif any(c.status == "error" for c in calls):
        resolution = "unresolved"
    else:
        resolution = "resolved" if intents else "unresolved"
    csat = None
    for i, m in enumerate(msgs):
        if m.role == "assistant" and re.search(r"rate|rating|1 to 5|one to five", m.text, re.I) and i + 1 < len(msgs):
            d = re.search(r"\b([1-5])\b", msgs[i + 1].text)
            csat = int(d.group(1)) if d else csat
    wf_fields = {k: None for k in fields}
    ptp = next((c for c in reversed(ok) if c.tool == "record_promise_to_pay"), None)
    if ptp:
        wf_fields.update({"ptp_date": ptp.args_redacted.get("ptp_date"), "ptp_amount": ptp.args_redacted.get("amount"),
                          "delay_reason": ptp.args_redacted.get("delay_reason")})
    asked = users[0][:120] if users else "nothing"
    did = ", ".join(i.replace("_", " ") for i in intents) or "no account action"
    return {"summary": f"Customer asked: \"{asked}\". Outcome: {resolution.replace('_', ' ')} ({did}).",
            "intents": intents, "sentiment_start": "negative" if users and NEG.search(users[0]) else "neutral",
            "sentiment_end": "positive" if users and POS.search(users[-1]) else ("negative" if users and NEG.search(users[-1]) else "neutral"),
            "resolution": resolution, "csat": csat, "feedback": None, "workflow_fields": wf_fields}


async def generate(rt, conversation_id: str) -> dict:
    async with rt.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            return {}
        msgs = (await s.execute(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at))).scalars().all()
        calls = (await s.execute(select(ToolCall).where(ToolCall.conversation_id == conversation_id).order_by(ToolCall.created_at))).scalars().all()
        wf = rt.workflows[conv.workflow_id]
        sel = rt.catalog.reasoning()           # a reasoning task: DeepSeek when configured
        result, by = None, "rule"
        if sel is not None and len(msgs) > 1:
            transcript = "\n".join(f"{m.role}: {m.spoken_text if m.spoken_text is not None else m.text}" for m in msgs)
            actions = "\n".join(f"- {c.tool} [{c.status}] {c.args_redacted}" for c in calls)
            try:
                result = await rt.catalog.get(sel.provider).complete_json(
                    model=sel.model, schema=schema(wf.insights.fields),
                    system="You analyse a finished customer-service conversation for a lender's operations team. Be factual and brief.",
                    prompt=f"Transcript:\n{transcript}\n\nActions taken:\n{actions or '- none'}")
                by = sel.label()
                missing = [k for k in ("summary", "intents", "sentiment_start", "sentiment_end", "resolution") if k not in (result or {})]
                if missing:
                    raise ValueError(f"insights missing {missing}")
            except Exception:  # noqa: BLE001
                log.exception("insights call failed; deriving by rule")
                result, by = None, "rule"
        if result is None:
            result = by_rule(conv, msgs, calls, wf.insights.fields)
        row = await s.get(ConversationInsight, conversation_id) or ConversationInsight(conversation_id=conversation_id)
        form_csat, form_feedback = row.csat, row.feedback
        for k in ("summary", "intents", "sentiment_start", "sentiment_end", "resolution", "workflow_fields"):
            setattr(row, k, result.get(k))
        row.csat = form_csat or result.get("csat")
        row.feedback = form_feedback or result.get("feedback")
        row.generated_by, row.generated_at = by, now()
        s.add(row)
        await s.commit()
        return result
