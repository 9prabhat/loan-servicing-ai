"""Signed tokens (HMAC-SHA256) for conversations, voice sessions and admin; masking helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time


class TokenError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(payload: dict, secret: str, ttl_s: int | None = None) -> str:
    body = dict(payload)
    if ttl_s:
        body["exp"] = int(time.time()) + ttl_s
    raw = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    mac = _b64(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    return f"{raw}.{mac}"


def verify(token: str, secret: str, typ: str) -> dict:
    try:
        raw, mac = token.split(".", 1)
    except ValueError as e:
        raise TokenError("malformed") from e
    good = _b64(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(good, mac):
        raise TokenError("bad signature")
    body = json.loads(_unb64(raw))
    if body.get("typ") != typ:
        raise TokenError("wrong token type")
    if body.get("exp") and body["exp"] < time.time():
        raise TokenError("expired")
    return body


def mask_digits(value: str | None, keep: int = 4) -> str | None:
    if not value:
        return value
    digits = re.sub(r"\D", "", value)
    return "•" * max(len(digits) - keep, 0) + digits[-keep:] if digits else value


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    user, domain = email.split("@", 1)
    return f"{user[0]}{'•' * max(len(user) - 2, 1)}{user[-1] if len(user) > 1 else ''}@{domain}"


def mask_loan(loan_id: str | None) -> str | None:
    return None if not loan_id else f"{loan_id[:2]}-••••-{loan_id[-4:]}"
