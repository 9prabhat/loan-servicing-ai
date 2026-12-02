"""Customer API: conversations, the identity form, turns over SSE, the card stream, PDFs, feedback, end,
and the voice bridge used by the private voice service."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..clock import aware, now
from ..documents.pdf import render_card_pdf
from ..ids import new_id
from ..models import ChatCard, Conversation, ConversationInsight, IdentityCheck, Message, Turn, VoiceTurnMetric
from ..runtime import cards
from ..runtime.loop import TurnRejected
from ..security import sign
from .deps import Caller, conversation_caller, path_caller
from .errors import ApiError, not_found

router = APIRouter(prefix="/v1", tags=["Customer"])


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


class StartIn(BaseModel):
    workflow: Literal["loan_servicing", "collections"] = "loan_servicing"
    channel: Literal["chat", "voice"] = "chat"


@router.post("/conversations", status_code=201)
async def start(body: StartIn, request: Request):
    rt = request.app.state.runtime
    conv, greeting = await rt.start_conversation(body.workflow, body.channel)
    wf = rt.workflows[body.workflow]
    token = sign({"typ": "conv", "cid": conv.id}, request.app.state.settings.secret_key)
    return {"conversation_id": conv.id, "token": token, "greeting": greeting, "workflow": wf.id,
            "identify_by": wf.verification.identify_by if wf.verification else [],
            "identity_card": cards.identity_form(wf.id, wf.verification.identify_by) if wf.verification else None}


class VerifyIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=120)
    date_of_birth: str = Field(min_length=6, max_length=40)


@router.post("/conversations/{conversation_id}/verify")
async def verify_form(conversation_id: str, body: VerifyIn, request: Request, caller: Caller = Depends(path_caller)):
    rt = request.app.state.runtime
    async with rt.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
    if conv is None:
        raise not_found("Conversation")
    wf = rt.workflows[conv.workflow_id]
    res = await rt.clients.identity.verify(conversation_id=conversation_id, identifier=body.identifier,
                                           date_of_birth=body.date_of_birth, channel=conv.channel,
                                           max_tries=wf.verification.max_tries, lock_minutes=wf.verification.lock_minutes)
    res.pop("customer_id", None)
    return res


class TurnIn(BaseModel):
    conversation_id: str
    text: str = Field(default="", max_length=2000)
    channel: Literal["chat", "voice"] = "chat"
    event: Literal["call_started", "verified"] | None = None


@router.post("/agent/turns")
async def turn(body: TurnIn, request: Request, authorization: str | None = Header(None)):
    conversation_caller(request, body.conversation_id, authorization)
    rt = request.app.state.runtime
    try:
        await rt.precheck(body.conversation_id)
    except TurnRejected as e:
        raise ApiError(e.status, e.code, e.message) from e
    if not body.text.strip() and body.event is None:
        raise ApiError(400, "invalid_request", "Text is required.")

    async def stream():
        async for event, data in rt.run_turn(body.conversation_id, body.text, body.channel, body.event):
            yield sse(event, data)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request, caller: Caller = Depends(path_caller)):
    rt = request.app.state.runtime
    async with rt.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
        msgs = (await s.execute(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at))).scalars().all()
        crds = (await s.execute(select(ChatCard).where(ChatCard.conversation_id == conversation_id).order_by(ChatCard.created_at))).scalars().all()
    return {"conversation_id": conv.id, "workflow": conv.workflow_id, "status": conv.status, "verified": conv.customer_ref is not None,
            "first_name": conv.customer_first_name,
            "messages": [{"role": m.role, "text": m.spoken_text if m.spoken_text is not None else m.text, "channel": m.channel,
                          "at": aware(m.created_at).isoformat()} for m in msgs],
            "cards": [c.payload | {"at": aware(c.created_at).isoformat()} for c in crds]}


@router.get("/conversations/{conversation_id}/cards")
async def card_stream(conversation_id: str, request: Request, caller: Caller = Depends(path_caller)):
    """Server-sent stream of new cards: the widget keeps it open during a voice call so tables land in the chat."""
    rt = request.app.state.runtime
    since = now() - timedelta(seconds=2)

    async def stream():
        nonlocal since
        seen: set[str] = set()
        idle = 0
        while not await request.is_disconnected():
            async with rt.sessionmaker() as s:
                rows = (await s.execute(select(ChatCard).where(ChatCard.conversation_id == conversation_id,
                                                               ChatCard.created_at >= since).order_by(ChatCard.created_at))).scalars().all()
                conv = await s.get(Conversation, conversation_id)
            for c in rows:
                if c.card_id not in seen:
                    seen.add(c.card_id)
                    yield sse("card", c.payload)
            if conv is None or conv.status == "ended":
                yield sse("end", {})
                return
            idle += 1
            if idle % 15 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/conversations/{conversation_id}/documents/{card_id}.pdf")
async def card_pdf(conversation_id: str, card_id: str, request: Request, caller: Caller = Depends(path_caller)):
    rt = request.app.state.runtime
    async with rt.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
        card = await s.get(ChatCard, card_id)
        wf = rt.workflows[conv.workflow_id]
        idle = conv.last_activity_at and now() - aware(conv.last_activity_at) > timedelta(minutes=wf.verification.idle_minutes)
        if conv.customer_ref is None or idle:
            raise ApiError(403, "not_verified", "Verify identity first.")
        if card is None or card.conversation_id != conversation_id or not card.payload.get("pdf"):
            raise not_found("Document")
        card.pdf_downloaded_at = now()
        await s.commit()
    pdf = render_card_pdf(card.payload, customer_name=conv.customer_first_name)
    name = f"{card.kind}-{(card.payload.get('loan_id') or 'doc')[-4:]}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


class FeedbackIn(BaseModel):
    csat: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


@router.post("/conversations/{conversation_id}/feedback")
async def feedback(conversation_id: str, body: FeedbackIn, request: Request, caller: Caller = Depends(path_caller)):
    async with request.app.state.runtime.sessionmaker() as s:
        row = await s.get(ConversationInsight, conversation_id) or ConversationInsight(conversation_id=conversation_id)
        row.csat, row.feedback = body.csat, body.comment
        s.add(row)
        await s.commit()
    return {"ok": True}


class EndIn(BaseModel):
    reason: str = "customer_closed"


@router.post("/conversations/{conversation_id}/end")
async def end(conversation_id: str, request: Request, body: EndIn | None = None, caller: Caller = Depends(path_caller)):
    async with request.app.state.runtime.sessionmaker() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv.status != "ended":
            conv.status, conv.ended_at, conv.end_reason = "ended", now(), (body.reason if body else "customer_closed")
            await s.commit()
    request.app.state.jobs.schedule_insights(conversation_id)
    return {"ok": True}


class VoiceEventIn(BaseModel):
    type: Literal["interrupted", "turn_metrics", "transcript"]
    turn_id: str | None = None
    spoken_text: str | None = None
    stt_ms: int | None = None
    llm_ttfb_ms: int | None = None
    tts_ttfb_ms: int | None = None
    e2e_ms: int | None = None
    interrupted: bool = False


@router.post("/conversations/{conversation_id}/events")
async def voice_event(conversation_id: str, body: VoiceEventIn, request: Request, caller: Caller = Depends(path_caller)):
    async with request.app.state.runtime.sessionmaker() as s:
        if body.type == "interrupted" and body.turn_id:
            # Upsert by turn id: the cancelled turn may not have been stored yet (see Runtime._persist_turn).
            msg = (await s.execute(select(Message).where(Message.conversation_id == conversation_id, Message.turn_id == body.turn_id,
                                                         Message.role == "assistant"))).scalar_one_or_none()
            if msg:
                msg.spoken_text = body.spoken_text or ""
            else:
                s.add(Message(id=new_id("m"), conversation_id=conversation_id, turn_id=body.turn_id, role="assistant",
                              channel="voice", text=body.spoken_text or "", spoken_text=body.spoken_text or ""))
        elif body.type == "turn_metrics" and body.turn_id:
            row = await s.get(VoiceTurnMetric, body.turn_id) or VoiceTurnMetric(turn_id=body.turn_id, conversation_id=conversation_id)
            for k in ("stt_ms", "llm_ttfb_ms", "tts_ttfb_ms", "e2e_ms", "interrupted"):
                setattr(row, k, getattr(body, k))
            s.add(row)
        await s.commit()
    return {"ok": True}


@router.get("/voice/availability")
async def voice_availability(request: Request):
    url = request.app.state.settings.voice_agent_url
    if not url:
        return {"available": False, "reason": "not_configured"}
    try:
        async with httpx.AsyncClient(timeout=1.0) as c:
            r = await c.get(f"{url.rstrip('/')}/health")
        return {"available": r.status_code == 200}
    except httpx.HTTPError:
        return {"available": False, "reason": "unreachable"}


class VoiceSessionIn(BaseModel):
    conversation_id: str | None = None
    workflow: Literal["loan_servicing", "collections"] = "loan_servicing"


@router.post("/voice/sessions", status_code=201)
async def voice_session(body: VoiceSessionIn, request: Request, authorization: str | None = Header(None)):
    settings, rt = request.app.state.settings, request.app.state.runtime
    if not settings.voice_agent_url:
        raise ApiError(503, "upstream_unavailable", "Voice is not available.")
    token = None
    if body.conversation_id:
        conversation_caller(request, body.conversation_id, authorization)
        cid = body.conversation_id
    else:
        conv, _ = await rt.start_conversation(body.workflow, "voice")
        cid = conv.id
        token = sign({"typ": "conv", "cid": cid}, settings.secret_key)
    voice_token = sign({"typ": "voice", "cid": cid, "connect_by": int(now().timestamp()) + 300}, settings.secret_key, ttl_s=3600)
    return {"conversation_id": cid, "voice_token": voice_token, "voice_url": settings.voice_agent_url, "token": token}
