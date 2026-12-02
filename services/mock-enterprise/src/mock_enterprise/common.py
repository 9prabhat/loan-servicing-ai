"""Shared helpers: money on the wire, today's date, the error format, the session dependency."""

from __future__ import annotations

import secrets
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession


def to_paise(value: str | int | Decimal) -> int:
    d = Decimal(str(value).replace(",", "")) * 100
    return int(d.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def money(paise: int | None) -> str | None:
    return None if paise is None else f"{Decimal(paise) / 100:.2f}"


def rate_str(bps: int) -> str:
    return f"{Decimal(bps) / 100:.2f}".rstrip("0").rstrip(".")


def to_bps(rate: str | Decimal) -> int:
    return int((Decimal(str(rate)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def new_id(prefix: str, n: int = 8) -> str:
    return f"{prefix}{secrets.token_hex(n // 2).upper()}"


def today(request: Request) -> date:
    return request.app.state.settings.app_today or date.today()


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status_code=status, detail={"code": code, "message": message})


def not_found(what: str = "Resource") -> ApiError:
    return ApiError(404, "not_found", f"{what} not found.")


async def get_session(request: Request):
    async with request.app.state.sessionmaker() as session:
        yield session


Session = AsyncSession
