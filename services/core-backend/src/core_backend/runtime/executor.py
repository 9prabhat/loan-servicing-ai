"""Runs one tool call: validate, scope, timeout, idempotency, record, audit (LLD: tool registry and executor)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import select

from ..ids import new_id
from ..integrations.http import NotFound, UpstreamError
from ..integrations.llm.base import ToolCall
from ..models import AuditLog, ChatCard, ToolCall as ToolCallRow
from ..security import mask_digits
from ..telemetry import tracer
from . import registry
from .context import TurnContext
from .registry import ToolError

log = logging.getLogger(__name__)
SECRET_ARGS = {"date_of_birth", "father_name"}
MASKED_ARGS = {"identifier", "loan_id", "mobile"}
UNAVAILABLE = ("Our loan system could not be reached just now. Apologise briefly and offer to raise a request "
               "so the team follows up. Do not guess any figure.")


@dataclass
class Outcome:
    call: ToolCall
    status: str                 # ok | not_found | refused | invalid | denied | error | replayed
    data: dict
    is_error: bool
    latency_ms: int
    card: dict | None = None
    extra_cards: list[dict] = field(default_factory=list)


def redact_args(args: dict) -> dict:
    out = {}
    for k, v in args.items():
        if k in SECRET_ARGS:
            out[k] = "[redacted]"
        elif k in MASKED_ARGS and isinstance(v, str):
            out[k] = (v[:2] + "-…" + v[-4:]) if k == "loan_id" and len(v) > 6 else mask_digits(v) if any(ch.isdigit() for ch in v) else v
        else:
            out[k] = v
    return out


def idempotency_key(conversation_id: str, tool: str, args: dict, by: list[str] | None) -> str:
    chosen = {k: args.get(k) for k in by} if by else args
    canonical = json.dumps(chosen, sort_keys=True, default=str, separators=(",", ":")).lower()
    return "ik_" + hashlib.sha256(f"{conversation_id}|{tool}|{canonical}".encode()).hexdigest()[:40]


async def execute(ctx: TurnContext, call: ToolCall, allowed: set[str]) -> Outcome:
    t0 = time.perf_counter()
    td = registry.get(call.name)
    with tracer.start_as_current_span(f"tool {call.name}") as span:
        span.set_attribute("tool.name", call.name)
        span.set_attribute("conversation.id", ctx.conversation_id)
        key = None
        args_for_record: dict = call.args if isinstance(call.args, dict) else {}
        try:
            if td is None or call.name not in allowed:
                return await _finish(ctx, call, span, t0, "denied", {"error": "unknown_tool",
                                     "message": "That tool is not available now."}, True, None, args_for_record, None)
            span.set_attribute("tool.kind", td.kind)
            if call.parse_error:
                return await _finish(ctx, call, span, t0, "invalid", {"error": "INVALID_JSON",
                                     "message": "The arguments were not valid JSON. Try again."}, True, None, args_for_record, None)
            try:
                args = td.args_model.model_validate(call.args)
            except ValidationError as e:
                msg = "; ".join(f"{'.'.join(map(str, er['loc']))}: {er['msg']}" for er in e.errors())
                return await _finish(ctx, call, span, t0, "invalid", {"error": "invalid_arguments", "message": msg}, True, None,
                                     args_for_record, None)
            args_for_record = args.model_dump(mode="json")
            if td.scope == "customer" and not ctx.verified:
                return await _finish(ctx, call, span, t0, "denied", {"error": "not_verified",
                                     "message": "Identity is not verified."}, True, None, args_for_record, None)
            kwargs = {}
            if td.kind == "action":
                key = idempotency_key(ctx.conversation_id, td.name, args_for_record, td.idempotent_by)
                kwargs["idempotency_key"] = key
                async with ctx.sessionmaker() as s:
                    prior = (await s.execute(select(ToolCallRow).where(ToolCallRow.idempotency_key == key,
                                                                       ToolCallRow.status == "ok").limit(1))).scalar_one_or_none()
                    prior_card = (await s.execute(select(ChatCard.payload).where(ChatCard.tool_call_id == prior.id))).scalar_one_or_none() \
                        if prior is not None else None
                if prior is not None:
                    span.set_attribute("tool.replayed", True)
                    out = await _finish(ctx, call, span, t0, "replayed", (prior.result or {}) | {"already_done_in_this_conversation": True},
                                        False, None, args_for_record, key)
                    out.card = prior_card
                    return out
            result = await asyncio.wait_for(td.fn(ctx, args, **kwargs), td.timeout_ms / 1000)
            extra, ctx.cards = list(ctx.cards), []
            out = await _finish(ctx, call, span, t0, "ok", result.data, result.is_error, result.card, args_for_record, key,
                                audit=(td.kind == "action", result.audit_target))
            out.extra_cards = extra
            return out
        except NotFound:
            return await _finish(ctx, call, span, t0, "not_found", {"error": "not_found",
                                 "message": "No matching record was found among this customer's loans or requests."}, True, None,
                                 args_for_record, None)
        except ToolError as e:
            return await _finish(ctx, call, span, t0, "refused", {"error": "not_allowed", "message": str(e)}, True, None,
                                 args_for_record, None)
        except (UpstreamError, asyncio.TimeoutError) as e:
            span.record_exception(e)
            return await _finish(ctx, call, span, t0, "error", {"error": "unavailable", "message": UNAVAILABLE}, True, None,
                                 args_for_record, None)
        except Exception as e:  # noqa: BLE001
            log.exception("tool %s failed", call.name)
            span.record_exception(e)
            return await _finish(ctx, call, span, t0, "error", {"error": "unavailable", "message": UNAVAILABLE}, True, None,
                                 args_for_record, None)


async def _finish(ctx: TurnContext, call: ToolCall, span, t0: float, status: str, data: dict, is_error: bool, card: dict | None,
                  args: dict, key: str | None, audit: tuple[bool, str | None] = (False, None)) -> Outcome:
    ms = int((time.perf_counter() - t0) * 1000)
    span.set_attribute("tool.status", status)
    if status in ("error",):
        from opentelemetry.trace import Status, StatusCode
        span.set_status(Status(StatusCode.ERROR, status))
    row_id = new_id("tc")
    if card is not None:
        card = dict(card)
        if card.get("pdf"):
            card["pdf_url"] = f"/v1/conversations/{ctx.conversation_id}/documents/{card['card_id']}.pdf"
    async with ctx.sessionmaker() as s:
        s.add(ToolCallRow(id=row_id, conversation_id=ctx.conversation_id, turn_id=ctx.turn_id, tool=call.name,
                          args_redacted=redact_args(args), result=data, status=status, latency_ms=ms,
                          idempotency_key=key if status == "ok" else None,
                          error=data.get("message") if is_error else None))
        if card is not None:
            s.add(ChatCard(card_id=card["card_id"], conversation_id=ctx.conversation_id, tool_call_id=row_id, kind=card["kind"],
                           payload=card))
        if audit[0] and status == "ok":
            s.add(AuditLog(id=new_id("au"), actor=f"agent:{ctx.channel}", action=call.name, target=audit[1],
                           detail={"conversation_id": ctx.conversation_id, "turn_id": ctx.turn_id, "args": redact_args(args)}))
        await s.commit()
    return Outcome(call, status, data, is_error, ms, card)
