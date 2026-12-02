from __future__ import annotations

import hmac

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ...security import sign
from ..errors import ApiError

router = APIRouter(prefix="/v1/admin", tags=["Admin"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(body: LoginIn, request: Request):
    s = request.app.state.settings
    if not (hmac.compare_digest(body.username, s.admin_username) and hmac.compare_digest(body.password, s.admin_password)):
        raise ApiError(401, "unauthorized", "Wrong username or password.")
    return {"token": sign({"typ": "admin", "sub": body.username}, s.secret_key, ttl_s=12 * 3600), "username": body.username}
