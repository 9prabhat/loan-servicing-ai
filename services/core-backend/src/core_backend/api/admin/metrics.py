"""Latency percentiles from spans, turns and voice metrics; trace trees for the waterfall view."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from ...clock import aware, now
from ...models import Conversation, Span, Turn, VoiceTurnMetric
from ..deps import admin
from ..errors import ApiError, not_found

router = APIRouter(prefix="/v1/admin", tags=["Admin"])
WINDOWS = {"15m": 15, "1h": 60, "6h": 360, "24h": 1440, "7d": 10080}


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = max(0, min(len(v) - 1, int(round(p / 100 * len(v) + 0.5)) - 1))
    return round(v[k], 1)


def summarise(groups: dict[str, list[float]], errors: dict[str, int]) -> list[dict]:
    return sorted([{"key": k, "count": len(v), "p50": pct(v, 50), "p95": pct(v, 95), "p99": pct(v, 99), "errors": errors.get(k, 0)}
                   for k, v in groups.items()], key=lambda r: -(r["p95"] or 0))


@router.get("/metrics/latency")
async def latency(request: Request, group: str = Query("route", pattern="^(route|tool|integration|model|turn|voice|sql)$"),
                  window: str = "1h", user: str = Depends(admin)):
    if window not in WINDOWS:
        raise ApiError(400, "invalid_request", f"window must be one of {', '.join(WINDOWS)}")
    since = now() - timedelta(minutes=WINDOWS[window])
    groups: dict[str, list[float]] = defaultdict(list)
    errors: dict[str, int] = defaultdict(int)
    async with request.app.state.runtime.sessionmaker() as s:
        if group == "voice":
            rows = (await s.execute(select(VoiceTurnMetric).where(VoiceTurnMetric.created_at >= since))).scalars().all()
            for r in rows:
                for k in ("stt_ms", "llm_ttfb_ms", "tts_ttfb_ms", "e2e_ms"):
                    if getattr(r, k) is not None:
                        groups[k].append(getattr(r, k))
            return {"group": group, "window": window, "rows": summarise(groups, {})}
        if group == "turn":
            rows = (await s.execute(select(Turn).where(Turn.created_at >= since))).scalars().all()
            for t in rows:
                if t.first_text_ms is not None:
                    groups[f"{t.channel} · first text"].append(t.first_text_ms)
                if t.total_ms is not None:
                    groups[f"{t.channel} · whole turn"].append(t.total_ms)
                if t.status != "ok":
                    errors[f"{t.channel} · whole turn"] += 1
            return {"group": group, "window": window, "rows": summarise(groups, errors)}
        q = select(Span.name, Span.kind, Span.duration_ms, Span.attrs, Span.status).where(Span.start_at >= since)
        q = {"route": q.where(Span.kind == "server"), "tool": q.where(Span.name.like("tool %")),
             "integration": q.where(Span.kind == "client", Span.name.not_like("db %")), "model": q.where(Span.name == "llm.call"),
             "sql": q.where(Span.name.like("db %"))}[group]
        for name, kind, ms, attrs, status in (await s.execute(q.limit(50000))).all():
            key = (attrs or {}).get("llm.model") if group == "model" else name
            if group == "model":
                key = f"{(attrs or {}).get('llm.provider')}/{key}"
                ttft = (attrs or {}).get("llm.ttft_ms")
                if ttft is not None:
                    groups[f"{key} · first token"].append(ttft)
                key = f"{key} · whole call"
            groups[key].append(ms)
            if status == "error":
                errors[key] += 1
    return {"group": group, "window": window, "rows": summarise(groups, errors)}


@router.get("/metrics/summary")
async def summary(request: Request, window: str = "24h", user: str = Depends(admin)):
    since = now() - timedelta(minutes=WINDOWS.get(window, 1440))
    async with request.app.state.runtime.sessionmaker() as s:
        turns = (await s.execute(select(Turn).where(Turn.created_at >= since))).scalars().all()
        convs = (await s.execute(select(func.count()).select_from(Conversation).where(Conversation.started_at >= since))).scalar_one()
        verified = (await s.execute(select(func.count()).select_from(Conversation).where(
            Conversation.started_at >= since, Conversation.customer_ref.is_not(None)))).scalar_one()
    chat = [t.first_text_ms for t in turns if t.channel == "chat" and t.first_text_ms is not None]
    voice = [t.first_text_ms for t in turns if t.channel == "voice" and t.first_text_ms is not None]
    return {"window": window, "conversations": convs, "verified_conversations": verified, "turns": len(turns),
            "gate_refusals": sum(t.gate_refusals for t in turns), "turn_errors": sum(t.status != "ok" for t in turns),
            "tool_calls": sum(t.tool_calls for t in turns), "llm_calls": sum(t.llm_calls for t in turns),
            "avg_input_tokens": round(sum(t.input_tokens for t in turns) / len(turns)) if turns else 0,
            "avg_output_tokens": round(sum(t.output_tokens for t in turns) / len(turns)) if turns else 0,
            "chat_first_text_p50": pct(chat, 50), "chat_first_text_p95": pct(chat, 95),
            "voice_first_text_p50": pct(voice, 50), "voice_first_text_p95": pct(voice, 95)}


@router.get("/traces")
async def recent_traces(request: Request, limit: int = Query(30, le=200), user: str = Depends(admin)):
    async with request.app.state.runtime.sessionmaker() as s:
        rows = (await s.execute(select(Span).where(Span.name == "agent.turn").order_by(Span.start_at.desc()).limit(limit))).scalars().all()
    return {"items": [{"trace_id": r.trace_id, "start_at": aware(r.start_at).isoformat(), "duration_ms": r.duration_ms,
                       "channel": r.attrs.get("channel"), "conversation_id": r.attrs.get("conversation.id"),
                       "first_text_ms": r.attrs.get("turn.first_text_ms"), "tools": r.attrs.get("turn.tool_calls"),
                       "model": r.attrs.get("llm.model"), "status": r.status} for r in rows]}


@router.get("/traces/{trace_id}")
async def trace(trace_id: str, request: Request, user: str = Depends(admin)):
    async with request.app.state.runtime.sessionmaker() as s:
        spans = (await s.execute(select(Span).where(Span.trace_id == trace_id).order_by(Span.start_at))).scalars().all()
    if not spans:
        raise not_found("Trace")
    t0 = aware(spans[0].start_at)
    return {"trace_id": trace_id, "spans": [{
        "span_id": x.span_id, "parent_id": x.parent_id, "name": x.name, "kind": x.kind, "service": x.service,
        "offset_ms": round((aware(x.start_at) - t0).total_seconds() * 1000, 2), "duration_ms": x.duration_ms,
        "status": x.status, "attrs": x.attrs} for x in spans]}
