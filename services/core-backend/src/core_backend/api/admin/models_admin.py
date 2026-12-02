"""Model settings: providers offered only where credentials exist; the choice per channel applies on the next turn."""

from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select

from ...clock import now
from ...integrations.llm.base import ChatMessage, TextDelta
from ...integrations.llm.catalog import Selection
from ...models import Setting
from ..deps import admin
from ..errors import ApiError
from .data import audit

router = APIRouter(prefix="/v1/admin", tags=["Admin"])


@router.get("/models")
async def get_models(request: Request, user: str = Depends(admin)):
    cat = request.app.state.runtime.catalog
    async with request.app.state.runtime.sessionmaker() as s:
        sel = {ch: (await cat.selection(s, ch)).as_dict() for ch in ("chat", "voice")}
    reasoning = cat.reasoning()
    return {"offered": cat.offered(), "selection": sel, "reasoning": reasoning.as_dict() if reasoning else None,
            "note": "Providers appear only when their API key is set in the server environment. Keys never leave the server."}


class ModelIn(BaseModel):
    channel: Literal["chat", "voice"]
    provider: str
    model: str
    effort: Literal["low", "medium", "high"] | None = None


@router.put("/models")
async def put_model(body: ModelIn, request: Request, user: str = Depends(admin)):
    cat = request.app.state.runtime.catalog
    sel = Selection(body.provider, body.model, body.effort)
    if not cat.valid(sel):
        raise ApiError(400, "invalid_request", "That provider or model is not available on this server.")
    async with request.app.state.runtime.sessionmaker() as s:
        row = await s.get(Setting, f"llm.{body.channel}") or Setting(key=f"llm.{body.channel}", value={})
        row.value, row.updated_at, row.updated_by = sel.as_dict(), now(), user
        s.add(row)
        await s.commit()
    cat.invalidate()
    await audit(request, user, "model.select", body.channel, sel.as_dict())
    return {"channel": body.channel, "selection": sel.as_dict()}


class TestIn(BaseModel):
    provider: str
    model: str


@router.post("/models/test")
async def test_model(body: TestIn, request: Request, user: str = Depends(admin)):
    """Checks the key works and measures time to first token on a one-line prompt."""
    cat = request.app.state.runtime.catalog
    try:
        provider = cat.get(body.provider)
    except KeyError as e:
        raise ApiError(400, "invalid_request", "Provider not available.") from e
    t0 = time.perf_counter()
    first, text = None, []
    try:
        turn = provider.start(model=body.model, system="Reply with the single word OK.", context="", tools=[], effort="low",
                              history=[ChatMessage("user", "Say OK.")])
        async for ev in turn.stream():
            if isinstance(ev, TextDelta):
                first = first or int((time.perf_counter() - t0) * 1000)
                text.append(ev.text)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    return {"ok": True, "first_token_ms": first, "total_ms": int((time.perf_counter() - t0) * 1000), "reply": "".join(text)[:50]}
