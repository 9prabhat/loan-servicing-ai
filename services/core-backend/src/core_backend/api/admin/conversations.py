from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select

from ...clock import aware
from ...insights import service as insights
from ...models import (ChatCard, Conversation, ConversationInsight, EmailMessage, IdentityCheck, Message, ToolCall, Turn,
                       VoiceTurnMetric)
from ..deps import admin
from ..errors import not_found

router = APIRouter(prefix="/v1/admin", tags=["Admin"])


def iso(d):
    return aware(d).isoformat() if d else None


@router.get("/conversations")
async def list_conversations(request: Request, workflow: str | None = None, status: str | None = None,
                             customer_id: str | None = None, limit: int = 50, offset: int = 0, user: str = Depends(admin)):
    async with request.app.state.runtime.sessionmaker() as s:
        stmt = select(Conversation, ConversationInsight).outerjoin(
            ConversationInsight, ConversationInsight.conversation_id == Conversation.id).order_by(Conversation.started_at.desc())
        count = select(func.count()).select_from(Conversation)
        if workflow:
            stmt, count = stmt.where(Conversation.workflow_id == workflow), count.where(Conversation.workflow_id == workflow)
        if status:
            stmt, count = stmt.where(Conversation.status == status), count.where(Conversation.status == status)
        if customer_id:
            stmt, count = stmt.where(Conversation.customer_ref == customer_id), count.where(Conversation.customer_ref == customer_id)
        rows = (await s.execute(stmt.limit(limit).offset(offset))).all()
        ids = [c.id for c, _ in rows]
        turns = dict((await s.execute(select(Turn.conversation_id, func.count()).where(Turn.conversation_id.in_(ids))
                                      .group_by(Turn.conversation_id))).all()) if ids else {}
        total = (await s.execute(count)).scalar_one()
    return {"total": total, "items": [{
        "conversation_id": c.id, "workflow": c.workflow_id, "channel": "voice" if c.used_voice else "chat", "status": c.status,
        "verified": c.customer_ref is not None, "customer_id": c.customer_ref, "first_name": c.customer_first_name,
        "model": f"{c.llm_provider}/{c.llm_model}" if c.llm_provider else None, "started_at": iso(c.started_at),
        "last_activity_at": iso(c.last_activity_at), "turns": turns.get(c.id, 0),
        "summary": i.summary if i else None, "sentiment_end": i.sentiment_end if i else None,
        "resolution": i.resolution if i else None, "csat": i.csat if i else None} for c, i in rows]}


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request, user: str = Depends(admin)):
    async with request.app.state.runtime.sessionmaker() as s:
        c = await s.get(Conversation, conversation_id)
        if c is None:
            raise not_found("Conversation")

        async def rows(model, order):
            return (await s.execute(select(model).where(model.conversation_id == conversation_id).order_by(order))).scalars().all()

        msgs, calls = await rows(Message, Message.created_at), await rows(ToolCall, ToolCall.created_at)
        crds, checks = await rows(ChatCard, ChatCard.created_at), await rows(IdentityCheck, IdentityCheck.at)
        turns, emails = await rows(Turn, Turn.created_at), await rows(EmailMessage, EmailMessage.sent_at)
        voice = await rows(VoiceTurnMetric, VoiceTurnMetric.created_at)
        ins = await s.get(ConversationInsight, conversation_id)
    return {
        "conversation_id": c.id, "workflow": c.workflow_id, "workflow_version": c.workflow_version, "status": c.status,
        "channel": "voice" if c.used_voice else "chat", "customer_id": c.customer_ref, "first_name": c.customer_first_name,
        "verified_at": iso(c.verified_at), "identifier_type": c.identifier_type, "model": f"{c.llm_provider}/{c.llm_model}",
        "started_at": iso(c.started_at), "ended_at": iso(c.ended_at), "end_reason": c.end_reason,
        "messages": [{"turn_id": m.turn_id, "role": m.role, "channel": m.channel, "text": m.text, "spoken_text": m.spoken_text,
                      "redacted": m.redacted, "at": iso(m.created_at)} for m in msgs],
        "tool_calls": [{"id": t.id, "turn_id": t.turn_id, "tool": t.tool, "args": t.args_redacted, "status": t.status,
                        "latency_ms": t.latency_ms, "error": t.error, "result": t.result, "at": iso(t.created_at)} for t in calls],
        "cards": [{"card_id": x.card_id, "kind": x.kind, "title": x.payload.get("title"), "pdf_downloaded_at": iso(x.pdf_downloaded_at),
                   "at": iso(x.created_at)} for x in crds],
        "identity_checks": [{"outcome": x.outcome, "try_no": x.try_no, "identifier_type": x.identifier_type, "channel": x.channel,
                             "at": iso(x.at)} for x in checks],
        "turns": [{"turn_id": t.id, "trace_id": t.trace_id, "channel": t.channel, "model": t.model, "first_text_ms": t.first_text_ms,
                   "total_ms": t.total_ms, "llm_calls": t.llm_calls, "tool_calls": t.tool_calls, "gate_refusals": t.gate_refusals,
                   "input_tokens": t.input_tokens, "output_tokens": t.output_tokens, "status": t.status, "at": iso(t.created_at)}
                  for t in turns],
        "emails": [{"document": e.document, "loan_id": e.loan_id, "to": e.to_masked, "status": e.status, "at": iso(e.sent_at)}
                   for e in emails],
        "voice_metrics": [{"turn_id": v.turn_id, "stt_ms": v.stt_ms, "llm_ttfb_ms": v.llm_ttfb_ms, "tts_ttfb_ms": v.tts_ttfb_ms,
                           "e2e_ms": v.e2e_ms, "interrupted": v.interrupted} for v in voice],
        "insights": None if ins is None else {
            "summary": ins.summary, "intents": ins.intents, "sentiment_start": ins.sentiment_start, "sentiment_end": ins.sentiment_end,
            "resolution": ins.resolution, "csat": ins.csat, "feedback": ins.feedback, "workflow_fields": ins.workflow_fields,
            "generated_by": ins.generated_by, "generated_at": iso(ins.generated_at)},
    }


@router.post("/conversations/{conversation_id}/insights")
async def regenerate(conversation_id: str, request: Request, user: str = Depends(admin)):
    return await insights.generate(request.app.state.runtime, conversation_id)
