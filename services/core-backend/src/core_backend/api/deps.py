from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, Query, Request

from ..security import TokenError, verify
from .errors import ApiError


@dataclass
class Caller:
    conversation_id: str
    kind: str            # conv | voice


def runtime(request: Request):
    return request.app.state.runtime


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def conversation_caller(request: Request, conversation_id: str, authorization: str | None, token: str | None = None) -> Caller:
    raw = _bearer(authorization) or token
    if not raw:
        raise ApiError(401, "unauthorized", "Missing token.")
    secret = request.app.state.settings.secret_key
    for typ in ("conv", "voice"):
        try:
            body = verify(raw, secret, typ)
        except TokenError:
            continue
        if body.get("cid") != conversation_id:
            break
        return Caller(conversation_id, typ)
    raise ApiError(401, "unauthorized", "Invalid token for this conversation.")


def path_caller(request: Request, conversation_id: str, authorization: str | None = Header(None),
                token: str | None = Query(None)) -> Caller:
    return conversation_caller(request, conversation_id, authorization, token)


def admin(request: Request, authorization: str | None = Header(None)) -> str:
    raw = _bearer(authorization)
    try:
        return verify(raw or "", request.app.state.settings.secret_key, "admin")["sub"]
    except TokenError as e:
        raise ApiError(401, "unauthorized", "Admin login required.") from e
