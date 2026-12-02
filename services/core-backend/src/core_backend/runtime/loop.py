"""The agent loop (LLD: the agent loop). One customer turn in, a stream of SSE events out.

- History is replayed as plain text; inside a turn the provider conversation is append-only.
- Before verification the only tool is verify_identity; a match starts a fresh provider turn with the
  verified tool set and the customer's pending question.
- Text passes the grounding gate sentence by sentence. At most 6 model calls per turn.
- Parallel tool calls run concurrently; results go back in one message.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import AsyncIterator
from datetime import timedelta

from opentelemetry.trace import Status, StatusCode
from sqlalchemy import select

from .. import clock
from ..clock import aware, now
from ..config import Settings
from ..ids import new_id
from ..integrations.http import UpstreamError
from ..integrations.llm.base import ChatMessage, Finished, Started, TextDelta, ToolCall, ToolResultIn
from ..integrations.llm.catalog import Catalog
from ..identity.service import REDACTED
from ..models import ChatCard, Conversation, Message, ToolCall as ToolCallRow, Turn
from ..telemetry import current_trace_id, tracer
from . import cards, prompts, registry
from .context import Clients, TurnContext
from .executor import execute
from .gate import Facts, Gate, SentenceBuffer
from .workflow_config import Workflow

log = logging.getLogger(__name__)
MAX_MODEL_CALLS = 6
TURNS_PER_MINUTE = 20
APOLOGY = "Sorry, I'm having trouble right now. Please try again in a moment."
VERIFIED_DETAILS = "(I shared my identity details, and they have been verified.)"
SHARED_DETAILS = "(I shared my identity details.)"
TOO_MANY_STEPS = "Sorry, that took longer than it should. I can raise a request so the team follows up."
PRODUCTS = {"HL": "Home loan", "PL": "Personal loan", "AL": "Auto loan"}


class TurnRejected(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


async def first_event_within(agen: AsyncIterator, timeout_s: float) -> AsyncIterator:
    it = agen.__aiter__()
    try:
        first = await asyncio.wait_for(it.__anext__(), timeout_s)
    except StopAsyncIteration:
        return
    yield first
    async for x in it:
        yield x


class Runtime:
    def __init__(self, *, settings: Settings, sessionmaker, clients: Clients, catalog: Catalog, workflows: dict[str, Workflow]):
        self.settings, self.sessionmaker, self.clients = settings, sessionmaker, clients
        self.catalog, self.workflows = catalog, workflows
        self._locks: dict[str, asyncio.Lock] = {}
        self._rate: dict[str, deque] = {}
        self._loans: dict[str, tuple[float, list[dict]]] = {}

    # ---- conversations --------------------------------------------------------------------------

    async def start_conversation(self, workflow_id: str, channel: str) -> tuple[Conversation, str]:
        wf = self.workflows[workflow_id]
        greeting = " ".join(wf.greeting.split())
        async with self.sessionmaker() as s:
            conv = Conversation(id=new_id("cv", 8), workflow_id=wf.id, workflow_version=wf.version, channel=channel,
                                used_voice=channel == "voice")
            s.add(conv)
            await s.flush()
            if channel == "chat":        # a call speaks its own greeting on connect (call_started)
                s.add(Message(id=new_id("m"), conversation_id=conv.id, role="assistant", channel=channel, text=greeting))
            await s.commit()
        return conv, greeting

    def invalidate_loans(self, customer_id: str | None = None) -> None:
        if customer_id:
            self._loans.pop(customer_id, None)
        else:
            self._loans.clear()

    async def customer_loans(self, customer_id: str) -> list[dict]:
        hit = self._loans.get(customer_id)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        try:
            loans = await self.clients.lms.list_loans(customer_id=customer_id)
        except UpstreamError:
            return []          # degrade: the model can still call get_loans, which reports the outage honestly
        view = [{"loan_id": l["loan_id"], "label": f"{PRODUCTS.get(l['product'], l['product'])} ending {l['loan_id'][-4:]}",
                 "status": l["status"]} for l in loans]
        self._loans[customer_id] = (time.monotonic() + 300, view)
        return view

    async def _history(self, s, conversation_id: str) -> list[ChatMessage]:
        rows = (await s.execute(select(Message).where(Message.conversation_id == conversation_id)
                                .order_by(Message.created_at, Message.id)
                                .execution_options(populate_existing=True))).scalars().all()
        return [ChatMessage(m.role, m.spoken_text if m.spoken_text is not None else m.text) for m in rows][-40:]

    async def _facts(self, s, conversation_id: str) -> Facts:
        f = Facts()
        f.add_date(clock.today())
        for (result,) in (await s.execute(select(ToolCallRow.result).where(
                ToolCallRow.conversation_id == conversation_id, ToolCallRow.status.in_(("ok", "replayed"))))).all():
            f.add_json(result or {})
        for (text,) in (await s.execute(select(Message.text).where(Message.conversation_id == conversation_id,
                                                                   Message.role == "user", Message.redacted.is_(False)))).all():
            f.add_text(text)
        return f

    def _check_rate(self, conversation_id: str) -> None:
        q = self._rate.setdefault(conversation_id, deque())
        t = time.monotonic()
        while q and t - q[0] > 60:
            q.popleft()
        if len(q) >= TURNS_PER_MINUTE:
            raise TurnRejected(429, "rate_limited", "Too many messages. Please wait a moment.")
        q.append(t)

    async def precheck(self, conversation_id: str) -> Conversation:
        async with self.sessionmaker() as s:
            conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise TurnRejected(404, "not_found", "Conversation not found.")
        if conv.status == "ended":
            raise TurnRejected(409, "conversation_ended", "This conversation has ended.")
        self._check_rate(conversation_id)
        return conv

    async def _persist_turn(self, conversation_id: str, turn_id: str, channel: str, said: list[str], stats: dict,
                            refusals: int, total_ms: int, status: str) -> None:
        """Store the agent's reply and the turn row. Upserts the reply by turn id: on a voice barge-in the
        `interrupted` event may have created it first with only the spoken part."""
        reply = " ".join(said)
        async with self.sessionmaker() as s:
            if reply:
                msg = (await s.execute(select(Message).where(Message.conversation_id == conversation_id,
                                                             Message.turn_id == turn_id,
                                                             Message.role == "assistant"))).scalar_one_or_none()
                if msg is None:
                    s.add(Message(id=new_id("m"), conversation_id=conversation_id, turn_id=turn_id, role="assistant",
                                  channel=channel, text=reply))
                else:
                    msg.text = reply
            if await s.get(Turn, turn_id) is None:
                s.add(Turn(id=turn_id, conversation_id=conversation_id, channel=channel, trace_id=current_trace_id(),
                           model=stats["model"], first_text_ms=stats["first_text_ms"], total_ms=total_ms,
                           llm_calls=stats["llm_calls"], tool_calls=stats["tools"], gate_refusals=refusals,
                           input_tokens=stats["in"], output_tokens=stats["out"], cache_read_tokens=stats["cache"],
                           status=status))
            await s.commit()

    # ---- the turn ---------------------------------------------------------------------------------

    async def run_turn(self, conversation_id: str, text: str, channel: str, event: str | None = None) -> AsyncIterator[tuple[str, dict]]:
        lock = self._locks.setdefault(conversation_id, asyncio.Lock())
        async with lock:
            turn = self._turn(conversation_id, (text or "").strip(), channel, event)
            try:
                async for ev in turn:
                    yield ev
            finally:
                await turn.aclose()     # a closed stream cancels the turn here, in this context, not at GC time

    async def _turn(self, conversation_id: str, text: str, channel: str, event: str | None):
        t0 = time.perf_counter()
        turn_id = new_id("t", 6)
        with tracer.start_as_current_span("agent.turn") as span:
            span.set_attribute("conversation.id", conversation_id)
            span.set_attribute("turn.id", turn_id)
            span.set_attribute("channel", channel)
            yield "turn", {"turn_id": turn_id, "trace_id": current_trace_id()}
            async with self.sessionmaker() as s:
                conv = await s.get(Conversation, conversation_id)
                wf = self.workflows[conv.workflow_id]
                span.set_attribute("workflow.id", wf.id)
                expired = False
                if conv.customer_ref and wf.verification and conv.last_activity_at and \
                        now() - aware(conv.last_activity_at) > timedelta(minutes=wf.verification.idle_minutes):
                    conv.customer_ref, conv.verified_at, expired = None, None, True
                conv.last_activity_at = now()
                if channel == "voice":
                    conv.used_voice = True
                sel = await self.catalog.selection(s, channel)
                conv.llm_provider, conv.llm_model = sel.provider, sel.model
                if text:
                    s.add(Message(id=new_id("m"), conversation_id=conversation_id, turn_id=turn_id, role="user", channel=channel,
                                  text=text))

                stats = {"llm_calls": 0, "tools": 0, "in": 0, "out": 0, "cache": 0, "first_text_ms": None, "model": sel.label()}
                said: list[str] = []
                status = "ok"
                try:
                    gate = Gate(await self._facts(s, conversation_id))
                    history_first = await self._history(s, conversation_id)
                    await s.commit()   # one transaction for the turn's setup; never hold one open while the model streams

                    def emit_text(sentences: list[str]):
                        for sentence in sentences:
                            if stats["first_text_ms"] is None:
                                stats["first_text_ms"] = int((time.perf_counter() - t0) * 1000)
                            said.append(sentence)
                            yield "text", {"text": sentence}

                    if event == "call_started":
                        for ev in emit_text([" ".join(wf.greeting.split())]):
                            yield ev
                    else:
                        ctx = TurnContext(conversation_id=conversation_id, turn_id=turn_id, channel=channel, workflow=wf,
                                          today=clock.today(), clients=self.clients, sessionmaker=self.sessionmaker,
                                          settings=self.settings, customer_id=conv.customer_ref,
                                          customer_first_name=conv.customer_first_name)
                        just_verified = event == "verified" and ctx.verified
                        try:
                            provider = self.catalog.get(sel.provider)
                            done = False
                            while not done:
                                tool_names = wf.tools_for(channel, ctx.verified)
                                loans = await self.customer_loans(ctx.customer_id) if ctx.verified else None
                                system = prompts.system_prompt(wf, channel, ctx.verified)
                                context = prompts.context_block(today=ctx.today, channel=channel, verified=ctx.verified,
                                                                first_name=ctx.customer_first_name, loans=loans,
                                                                just_verified=just_verified, expired=expired)
                                if history_first is not None:
                                    history, history_first = history_first, None
                                else:
                                    history = await self._history(s, conversation_id)
                                    await s.commit()
                                # The stored transcript keeps the redaction; the model is told plainly what it stands
                                # for, so a placeholder is never read as an unanswered message about the date of birth.
                                said_details = VERIFIED_DETAILS if ctx.verified else SHARED_DETAILS
                                history = [ChatMessage(m.role, said_details) if m.role == "user" and m.text == REDACTED
                                           else m for m in history]
                                if just_verified and event == "verified" and (not history or history[-1].role != "user"):
                                    history.append(ChatMessage("user", "(I have confirmed my identity in the form.)"))
                                if not history or history[-1].role != "user":
                                    history.append(ChatMessage("user", "(continue)"))
                                pturn = provider.start(model=sel.model, system=system, context=context, history=history,
                                                       tools=registry.specs(tool_names), effort=sel.effort)
                                restart = False
                                while True:
                                    if stats["llm_calls"] >= MAX_MODEL_CALLS:
                                        for ev in emit_text([TOO_MANY_STEPS]):
                                            yield ev
                                        done = True
                                        break
                                    stats["llm_calls"] += 1
                                    calls: list[ToolCall] = []
                                    buf = SentenceBuffer()
                                    with tracer.start_as_current_span("llm.call") as lspan:
                                        lspan.set_attribute("llm.provider", sel.provider)
                                        lspan.set_attribute("llm.model", sel.model)
                                        lspan.set_attribute("llm.call_no", stats["llm_calls"])
                                        t_call = time.perf_counter()
                                        first_tok = None
                                        async for ev in first_event_within(pturn.stream(), self.settings.llm_first_token_timeout_s):
                                            if isinstance(ev, Started):
                                                lspan.set_attribute("llm.served_model", ev.model)
                                            elif isinstance(ev, TextDelta):
                                                if first_tok is None:
                                                    first_tok = int((time.perf_counter() - t_call) * 1000)
                                                    lspan.set_attribute("llm.ttft_ms", first_tok)
                                                for out in emit_text(gate.process(buf.feed(ev.text))):
                                                    yield out
                                            elif isinstance(ev, ToolCall):
                                                calls.append(ev)
                                            elif isinstance(ev, Finished):
                                                stats["in"] += ev.usage.input_tokens
                                                stats["out"] += ev.usage.output_tokens
                                                stats["cache"] += ev.usage.cache_read_tokens
                                                lspan.set_attribute("llm.stop_reason", ev.stop_reason)
                                                lspan.set_attribute("llm.input_tokens", ev.usage.input_tokens)
                                                lspan.set_attribute("llm.output_tokens", ev.usage.output_tokens)
                                                lspan.set_attribute("llm.cache_read_tokens", ev.usage.cache_read_tokens)
                                        for out in emit_text(gate.process(buf.flush())):
                                            yield out
                                        lspan.set_attribute("llm.tool_calls", len(calls))
                                    if gate.refused or not calls:
                                        done = True
                                        break
                                    for c in calls:
                                        yield "tool_started", {"call_id": c.id, "tool": c.name}
                                    outcomes = await asyncio.gather(*(execute(ctx, c, set(tool_names)) for c in calls))
                                    stats["tools"] += len(calls)
                                    results, verified_now = [], False
                                    for o in outcomes:
                                        yield "tool_finished", {"call_id": o.call.id, "tool": o.call.name, "status": o.status,
                                                                "ms": o.latency_ms}
                                        for c in ([o.card] if o.card else []) + o.extra_cards:
                                            yield "card", c
                                        if o.status == "error":
                                            yield "notice", {"kind": "tool_error", "tool": o.call.name}
                                        if not o.is_error:
                                            gate.facts.add_json(o.data)
                                        results.append(ToolResultIn(o.call.id, o.call.name, json.dumps(o.data, default=str), o.is_error))
                                        if o.call.name == "verify_identity" and o.data.get("status") == "matched":
                                            verified_now = True
                                    if verified_now:
                                        yield "verified", {"first_name": ctx.customer_first_name}
                                        just_verified, restart = True, True
                                        break
                                    pturn.add_tool_results(results)
                                if not restart:
                                    done = True
                        except Exception as e:  # noqa: BLE001  provider errors, first-token timeout
                            log.warning("turn failed: %s", e, exc_info=not isinstance(e, asyncio.TimeoutError))
                            span.record_exception(e)
                            span.set_status(Status(StatusCode.ERROR, type(e).__name__))
                            status = "error"
                            said.append(APOLOGY)
                            yield "error", {"code": "upstream_unavailable", "message": APOLOGY}
                        if gate.refusals:
                            yield "notice", {"kind": "gate_refusal"}
                        # The in-chat form, on chat and also during a call (the browser shows it in the call's thread;
                    # the voice service ignores cards), so a caller can type details instead of speaking them.
                    if event != "call_started" and channel in ("chat", "voice") and wf.verification and not ctx.verified \
                            and status == "ok":
                            form = cards.identity_form(wf.id, wf.verification.identify_by)
                            s.add(ChatCard(card_id=form["card_id"], conversation_id=conversation_id, kind="identity", payload=form))
                            yield "card", form

                    total_ms = int((time.perf_counter() - t0) * 1000)
                    await s.commit()      # the identity form card, if one was added
                    await self._persist_turn(conversation_id, turn_id, channel, said, stats, gate.refusals, total_ms, status)
                    for k, v in (("turn.first_text_ms", stats["first_text_ms"]), ("turn.total_ms", total_ms),
                                 ("turn.llm_calls", stats["llm_calls"]), ("turn.tool_calls", stats["tools"]),
                                 ("turn.gate_refusals", gate.refusals), ("llm.model", stats["model"]), ("turn.status", status)):
                        if v is not None:
                            span.set_attribute(k, v)
                    yield "done", {"turn_id": turn_id, "first_text_ms": stats["first_text_ms"], "total_ms": total_ms,
                                   "model": stats["model"], "gate_refusals": gate.refusals}
                except (asyncio.CancelledError, GeneratorExit):
                    # The caller hung up, barged in or superseded the turn: keep what was said, so the
                    # voice service's `interrupted` event (or the next turn) finds this turn's record.
                    refusals = gate.refusals if "gate" in locals() else 0
                    await asyncio.shield(self._persist_turn(conversation_id, turn_id, channel, said, stats, refusals,
                                                            int((time.perf_counter() - t0) * 1000), "cancelled"))
                    raise
