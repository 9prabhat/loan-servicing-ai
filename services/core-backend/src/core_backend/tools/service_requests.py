from __future__ import annotations

from datetime import date

from pydantic import Field
from sqlalchemy import select

from ..integrations.http import NotFound
from ..models import Message
from ..runtime import cards
from ..runtime.context import TurnContext
from ..runtime.registry import Args, ToolError, ToolResult, tool
from .common import dt

SLA_TEXT = {4: "within 4 hours", 24: "within 24 hours", 48: "within 48 hours", 72: "within 3 days", 120: "within 5 days",
            168: "within 7 days"}


def raised_when(raised: date, today: date) -> str:
    """Relative to the business date, so the model matches "last month" without date arithmetic."""
    if raised == today:
        return "today"
    if (today - raised).days == 1:
        return "yesterday"
    months = (today.year - raised.year) * 12 + today.month - raised.month
    return "this month" if months == 0 else "last month" if months == 1 else f"{months} months ago"


def sr_view(sr: dict, today: date | None = None) -> dict:
    raised = date.fromisoformat(sr["created_at"][:10])
    return {"sr_id": sr["sr_id"], "category": sr["category"], "status": sr["status"], "loan_id": sr.get("loan_id"),
            "raised_on": dt(raised), **({"raised_when": raised_when(raised, today)} if today else {}),
            "description": sr["description"],
            "resolution_note": sr.get("resolution_note"), "resolved_on": dt(sr["resolved_at"][:10]) if sr.get("resolved_at") else None,
            "expected": SLA_TEXT.get(sr.get("sla_hours"), f"within {sr.get('sla_hours')} hours"),
            "timeline": [{"on": dt(e["at"][:10]), "status": e.get("to_status"), "note": e.get("note")} for e in sr.get("events", [])]}


def sr_card(sr: dict, merged: bool = False) -> dict:
    v = sr_view(sr)
    return cards.card("service_request", f"Request {sr['sr_id']}", subtitle=sr["category"].replace("_", " ").capitalize(),
                      rows=[["Status", sr["status"].replace("_", " ")], ["Loan", sr.get("loan_id") or "—"],
                            ["Expected", v["expected"]]] + ([["Note", "Added to your open request"]] if merged else []),
                      note=sr["description"][:300], loan_id=sr.get("loan_id"))


class SrQuery(Args):
    sr_id: str | None = Field(default=None, description="A request number like SR-123456, only if the customer gave one")


@tool(name="get_service_requests", kind="read",
      description="The customer's recent service requests, open and resolved, newest first: each with the date it was "
                  "raised, status, timeline and resolution note. Match the one the customer means by what they say "
                  "by its raised_when (today, last month...). For a resolved request, read its resolution_note word for word.")
async def get_service_requests(ctx: TurnContext, args: SrQuery) -> ToolResult:
    if args.sr_id:
        try:
            sr = await ctx.crm.get_service_request(args.sr_id.strip().upper())
        except NotFound:
            sr = None
        if not sr or sr["customer_id"] != ctx.customer_id:
            raise NotFound(args.sr_id)
        items = [sr]
    else:
        items = (await ctx.crm.list_service_requests(customer_id=ctx.customer_id, limit=10))["items"]
    views = [sr_view(s, ctx.today) for s in items]
    card = cards.card("service_requests", "Your requests", subtitle=f"{len(views)} most recent", table={
        "columns": ["Request", "Raised", "Status", "Resolution note"],
        "rows": [[v["sr_id"], v["raised_on"], v["status"].replace("_", " "), v.get("resolution_note") or "—"] for v in views]},
    ) if views else None       # the note is shown word for word, built in code: it never passes through the model
    return ToolResult({"requests": views, "count": len(items)}, card=card)


class SrArgs(Args):
    loan_id: str | None = Field(default=None, description="The loan this is about")
    category: str = Field(description="One of the request categories listed in your instructions")
    description: str = Field(description="What the customer needs, in their words plus the facts you checked", max_length=1000)
    priority: str = Field(default="normal", pattern=r"^(low|normal|high)$")


@tool(name="create_service_request", kind="action", idempotent_by=["loan_id", "category"],
      description="Raise a service request when a person must act. A repeat of an open request on the same loan and "
                  "category is merged into it. Read the request number back to the customer.")
async def create_service_request(ctx: TurnContext, args: SrArgs, idempotency_key: str = "") -> ToolResult:
    if args.category not in ctx.workflow.sr_categories and args.category != "callback":
        raise ToolError(f"Unknown category. Use one of: {', '.join(ctx.workflow.sr_categories)}.")
    if args.loan_id:
        await ctx.lms.get_loan(args.loan_id.upper(), customer_id=ctx.customer_id)
    sr = await ctx.crm.create_service_request({
        "customer_id": ctx.customer_id, "loan_id": args.loan_id.upper() if args.loan_id else None, "category": args.category,
        "priority": args.priority, "description": args.description, "created_via": ctx.channel,
        "source_conversation": ctx.conversation_id}, idempotency_key=idempotency_key)
    merged = sr.get("outcome") == "merged"
    return ToolResult({"sr_id": sr["sr_id"], "status": sr["status"], "merged_into_existing": merged,
                       "expected": SLA_TEXT.get(sr["sla_hours"], f"within {sr['sla_hours']} hours")},
                      card=sr_card(sr, merged), audit_target=sr["sr_id"])


class EscalateArgs(Args):
    reason: str = Field(description="Why the customer wants a person", max_length=500)
    loan_id: str | None = None


@tool(name="escalate_to_human", kind="action", idempotent_by=["loan_id"],
      description="Request a callback from a person, with a summary of this conversation so the customer need not repeat themselves.")
async def escalate_to_human(ctx: TurnContext, args: EscalateArgs, idempotency_key: str = "") -> ToolResult:
    async with ctx.sessionmaker() as s:
        msgs = (await s.execute(select(Message).where(Message.conversation_id == ctx.conversation_id)
                                .order_by(Message.created_at.desc()).limit(8))).scalars().all()
    transcript = " | ".join(f"{m.role}: {(m.spoken_text or m.text)[:160]}" for m in reversed(msgs))
    if args.loan_id:
        await ctx.lms.get_loan(args.loan_id.upper(), customer_id=ctx.customer_id)
    sr = await ctx.crm.create_service_request({
        "customer_id": ctx.customer_id, "loan_id": args.loan_id.upper() if args.loan_id else None, "category": "callback",
        "priority": "high", "description": f"Callback requested: {args.reason}. Recent conversation: {transcript}"[:3900],
        "created_via": ctx.channel, "source_conversation": ctx.conversation_id}, idempotency_key=idempotency_key)
    return ToolResult({"sr_id": sr["sr_id"], "expected": "a call from our team within 4 hours, between 8 am and 7 pm"},
                      card=sr_card(sr, sr.get("outcome") == "merged"), audit_target=sr["sr_id"])
