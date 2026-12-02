from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from pydantic import Field

from ..finance import D
from ..runtime import cards
from ..runtime.context import TurnContext
from ..runtime.registry import Args, ToolError, ToolResult, tool
from .common import amt, dt, label, overdue, owned_loan


class LinkArgs(Args):
    loan_id: str
    amount: str | None = Field(default=None, pattern=r"^\d+(\.\d{1,2})?$",
                               description="Leave empty: the overdue amount including charges is used")


async def _amount(ctx: TurnContext, loan: dict, asked: str | None) -> Decimal:
    """The overdue total by default. A stated amount must be one the record supports."""
    emis, total, one_emi = await overdue(ctx, loan)
    if asked is None:
        if total <= 0:
            raise ToolError("Nothing is overdue on this loan.")
        return total
    if D(asked) in (total, emis, one_emi):
        return D(asked)
    raise ToolError(f"That amount is not on the loan record. Leave amount empty to use the overdue amount of {amt(total)}.")


@tool(name="create_payment_link", kind="action", idempotent_by=["loan_id", "amount"],
      description="Create a payment link for an amount on a loan. The customer gets a Pay button in the chat.")
async def create_payment_link(ctx: TurnContext, args: LinkArgs, idempotency_key: str = "") -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    amount = await _amount(ctx, loan, args.amount)
    link = await ctx.clients.payments.create_link(loan["loan_id"], ctx.customer_id, f"{amount:.2f}", idempotency_key)
    data = {"link_id": link["link_id"], "amount": amt(link["amount"]), "expires": dt(link["expires_at"][:10]), "url": link["url"]}
    return ToolResult(data, card=cards.card("payment_link", f"Pay {data['amount']}", subtitle=label(loan),
                                            rows=[["Amount", data["amount"]], ["Link valid until", data["expires"]]],
                                            actions=[{"kind": "link", "label": f"Pay {data['amount']}", "url": link["url"]}],
                                            loan_id=loan["loan_id"]), audit_target=link["link_id"])


class PtpArgs(Args):
    loan_id: str
    ptp_date: date = Field(description="Date the customer will pay, YYYY-MM-DD, within 30 days")
    amount: str | None = Field(default=None, pattern=r"^\d+(\.\d{1,2})?$",
                               description="Leave empty: the overdue amount including charges is used")
    delay_reason: str = Field(max_length=300, description="Why the EMI was missed, in the customer's words")


@tool(name="record_promise_to_pay", kind="action", idempotent_by=["loan_id", "ptp_date", "amount"],
      description="Record the customer's promise to pay an amount on a date within the next 30 days.")
async def record_promise_to_pay(ctx: TurnContext, args: PtpArgs, idempotency_key: str = "") -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    if args.ptp_date < ctx.today or args.ptp_date > ctx.today + timedelta(days=30):
        raise ToolError(f"The date must be between {dt(ctx.today)} and {dt(ctx.today + timedelta(days=30))}.")
    amount = await _amount(ctx, loan, args.amount)
    p = await ctx.crm.create_promise_to_pay({"customer_id": ctx.customer_id, "loan_id": loan["loan_id"],
                                             "ptp_date": args.ptp_date.isoformat(), "amount": f"{amount:.2f}",
                                             "delay_reason": args.delay_reason, "source_conversation": ctx.conversation_id},
                                            idempotency_key=idempotency_key)
    return ToolResult({"recorded": True, "ptp_date": dt(p["ptp_date"]), "amount": amt(p["amount"]), "loan": label(loan)},
                      audit_target=p["id"])
