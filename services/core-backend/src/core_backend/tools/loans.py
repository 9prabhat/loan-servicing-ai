from __future__ import annotations

import asyncio

from datetime import date

from pydantic import Field

from ..finance import D, position
from ..runtime import cards
from ..runtime.context import TurnContext
from ..runtime.registry import Args, NoArgs, ToolResult, tool
from .common import PRODUCTS, LoanArgs, amt, dt, label, loan_rows, owned_loan, unpaid_charges


@tool(name="get_loans", kind="read", description="List the verified customer's loans: number, product, status and EMI.")
async def get_loans(ctx: TurnContext, args: NoArgs) -> ToolResult:
    loans = await ctx.lms.list_loans(customer_id=ctx.customer_id)
    return ToolResult({"loans": [{"loan_id": l["loan_id"], "product": PRODUCTS.get(l["product"]), "ending": l["loan_id"][-4:],
                                  "status": l["status"], "emi": amt(l["emi"])} for l in loans]})


@tool(name="get_loan_summary", kind="read",
      description="Key figures for one loan as of today: EMI, next due date, principal outstanding, EMIs left, overdue amount, rate.")
async def get_loan_summary(ctx: TurnContext, args: LoanArgs) -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    rows, charges = await asyncio.gather(loan_rows(ctx, loan["loan_id"]), ctx.lms.get_charges(loan["loan_id"]))
    pos = position(rows, ctx.today, D(loan["principal"]))
    unpaid = unpaid_charges(charges)
    nxt = pos.next_due
    data = {
        "loan_id": loan["loan_id"], "loan": label(loan), "status": loan["status"], "emi": amt(loan["emi"]),
        "next_due_date": dt(nxt.due_date) if nxt else None, "next_due_amount": amt(nxt.emi) if nxt else None,
        "principal_outstanding": amt(pos.principal_outstanding), "emis_left": pos.emis_left, "emis_total": pos.emis_total,
        "annual_rate": f"{D(loan['annual_rate'])}%", "rate_type": loan["rate_type"],
        "overdue_emis": len(pos.overdue_emis), "overdue_amount": amt(pos.overdue_amount),
        "overdue_since": dt(pos.overdue_emis[0].due_date) if pos.overdue_emis else None,
        "unpaid_charges": amt(unpaid), "total_overdue_with_charges": amt(pos.overdue_amount + unpaid),
        "as_of": dt(ctx.today),
    }
    rows_ = [["EMI", data["emi"]], ["Next due", f"{data['next_due_amount']} on {data['next_due_date']}" if nxt else "No more EMIs"],
             ["Principal outstanding", data["principal_outstanding"]], ["EMIs left", f"{pos.emis_left} of {pos.emis_total}"],
             ["Interest rate", f"{data['annual_rate']} {loan['rate_type']}"]]
    if pos.overdue_emis:
        rows_.append(["Overdue", f"{data['overdue_amount']} ({len(pos.overdue_emis)} EMI since {data['overdue_since']})"])
    if unpaid:
        rows_.append(["Unpaid charges", data["unpaid_charges"]])
    return ToolResult(data, card=cards.card("loan_summary", label(loan), subtitle=f"As of {dt(ctx.today)}", rows=rows_,
                                            loan_id=loan["loan_id"]))


class ScheduleArgs(LoanArgs):
    include_paid: bool = Field(default=False, description="Include instalments already paid")


@tool(name="get_emi_schedule", kind="read",
      description="The EMI schedule for one loan (remaining instalments by default). The full table is shown to the customer "
                  "as a card; you only summarise it.")
async def get_emi_schedule(ctx: TurnContext, args: ScheduleArgs) -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    rows = await loan_rows(ctx, loan["loan_id"])
    shown = rows if args.include_paid else [r for r in rows if r.status != "paid"]
    table = {"columns": ["#", "Due date", "EMI", "Principal", "Interest", "Balance", "Status"],
             "rows": [[r.n, dt(r.due_date), amt(r.emi), amt(r.principal), amt(r.interest), amt(r.closing), r.status] for r in shown]}
    first, last = (shown[0], shown[-1]) if shown else (None, None)
    data = {"loan_id": loan["loan_id"], "loan": label(loan), "instalments_shown": len(shown), "emi": amt(loan["emi"]),
            "first_shown": {"n": first.n, "due_date": dt(first.due_date), "emi": amt(first.emi), "principal": amt(first.principal),
                            "interest": amt(first.interest)} if first else None,
            "last_due_date": dt(last.due_date) if last else None,
            "interest_remaining": amt(sum((r.interest for r in shown if r.status != "paid"), D("0"))),
            "card": "The full table is in the chat as a card with a PDF download."}
    return ToolResult(data, card=cards.card("emi_schedule", f"EMI schedule · {label(loan)}",
                                            subtitle=f"{len(shown)} instalments · last on {data['last_due_date']}", table=table,
                                            rows=[["EMI", amt(loan["emi"])], ["Interest still to pay", data["interest_remaining"]]],
                                            pdf=True, loan_id=loan["loan_id"]))


class PaymentArgs(LoanArgs):
    since: date | None = Field(default=None, description="Only payments on or after this date (YYYY-MM-DD)")


@tool(name="get_payments", kind="read",
      description="Payments received on a loan (date, amount, mode, reference) and any instalments still unpaid.")
async def get_payments(ctx: TurnContext, args: PaymentArgs) -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    pays, rows = await asyncio.gather(ctx.lms.get_payments(loan["loan_id"], since=args.since.isoformat() if args.since else None),
                                      loan_rows(ctx, loan["loan_id"]))
    unpaid = [r for r in rows if r.status == "overdue"]
    return ToolResult({"loan_id": loan["loan_id"], "loan": label(loan),
                       "payments": [{"paid_on": dt(p["paid_on"]), "amount": amt(p["amount"]), "mode": p["mode"], "reference": p["utr"],
                                     "applied_to_emi": p["applied_to_n"]} for p in pays[:12]],
                       "unpaid_instalments": [{"n": r.n, "due_date": dt(r.due_date), "emi": amt(r.emi)} for r in unpaid],
                       "last_payment": dt(pays[0]["paid_on"]) if pays else None})
