"""Helpers shared by tools: ownership-checked loan reads and display formatting the model can say verbatim."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..finance import D, Row, rs
from ..runtime.context import TurnContext
from ..runtime.registry import Args

PRODUCTS = {"HL": "Home loan", "PL": "Personal loan", "AL": "Auto loan"}


def amt(x) -> str:
    d = D(x)
    return rs(d, 0) if d == d.to_integral_value() else rs(d, 2)


def dt(x: str | date | None) -> str | None:
    if x is None:
        return None
    d = date.fromisoformat(x) if isinstance(x, str) else x
    return f"{d.day} {d:%b %Y}"


def label(loan: dict) -> str:
    return f"{PRODUCTS.get(loan['product'], loan['product'])} ending {loan['loan_id'][-4:]}"


class LoanArgs(Args):
    loan_id: str


async def owned_loan(ctx: TurnContext, loan_id: str) -> dict:
    """NotFound for a missing loan and for someone else's loan alike."""
    return await ctx.lms.get_loan(loan_id.strip().upper(), customer_id=ctx.customer_id)


async def loan_rows(ctx: TurnContext, loan_id: str) -> list[Row]:
    return [Row.from_lms(r) for r in await ctx.lms.get_schedule(loan_id)]


async def overdue(ctx: TurnContext, loan: dict) -> tuple[Decimal, Decimal, Decimal]:
    """(overdue EMIs, overdue EMIs + unpaid charges, one EMI) for a loan, from the LMS. Amounts the
    collections actions may use: the model never chooses a figure."""
    import asyncio
    from ..finance import position
    rows, charges = await asyncio.gather(loan_rows(ctx, loan["loan_id"]), ctx.lms.get_charges(loan["loan_id"]))
    pos = position(rows, ctx.today, D(loan["principal"]))
    return pos.overdue_amount, pos.overdue_amount + unpaid_charges(charges), D(loan["emi"])


def unpaid_charges(charges: list[dict]) -> Decimal:
    return sum((D(c["amount"]) + D(c.get("gst") or "0") for c in charges if c["status"] == "unpaid"), Decimal("0"))
