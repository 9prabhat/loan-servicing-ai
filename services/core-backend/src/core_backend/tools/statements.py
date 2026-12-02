from __future__ import annotations

import asyncio

from datetime import date

from pydantic import Field

from ..finance import Row, financial_year, statement
from ..runtime import cards
from ..runtime.context import TurnContext
from ..runtime.registry import ToolError, ToolResult, tool
from .common import LoanArgs, amt, dt, label, owned_loan


class StatementArgs(LoanArgs):
    from_date: date | None = Field(default=None, description="Start date YYYY-MM-DD (default: start of this financial year)")
    to_date: date | None = Field(default=None, description="End date YYYY-MM-DD (default: end of this financial year)")


@tool(name="get_statement", kind="read",
      description="Statement of account for a date range (default this financial year, 1 Apr to 31 Mar): opening and closing "
                  "balance, EMIs paid, principal and interest paid, charges and payments. Shown as a card with a PDF.")
async def get_statement(ctx: TurnContext, args: StatementArgs) -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    fy_start, fy_end = financial_year(ctx.today)
    start, end = args.from_date or fy_start, args.to_date or fy_end
    if start > end:
        raise ToolError("The start date is after the end date.")
    sched, pays, charges = await asyncio.gather(ctx.lms.get_schedule(loan["loan_id"]), ctx.lms.get_payments(loan["loan_id"]),
                                                ctx.lms.get_charges(loan["loan_id"]))
    s = statement(loan, [Row.from_lms(r) for r in sched], pays, charges, start, end)
    data = {"loan_id": loan["loan_id"], "loan": label(loan), "from": dt(start), "to": dt(end),
            "opening_balance": amt(s["opening_balance"]), "closing_balance": amt(s["closing_balance"]),
            "emis_due": s["emis_due"], "emis_paid": s["emis_paid"], "amount_paid": amt(s["amount_paid"]),
            "principal_repaid": amt(s["principal_repaid"]), "interest_paid": amt(s["interest_paid"]),
            "charges_levied": amt(s["charges_levied"]), "payments_count": len(s["payments"])}
    table = {"columns": ["Date", "Amount", "Mode", "Reference"],
             "rows": [[dt(p["paid_on"]), amt(p["amount"]), p["mode"], p["utr"]] for p in s["payments"]]}
    rows_ = [["Opening balance", data["opening_balance"]], ["Principal repaid", data["principal_repaid"]],
             ["Interest paid", data["interest_paid"]], ["Charges levied", data["charges_levied"]],
             ["Closing balance", data["closing_balance"]], ["EMIs paid", f"{s['emis_paid']} of {s['emis_due']} due"]]
    return ToolResult(data, card=cards.card("statement", f"Statement · {label(loan)}", subtitle=f"{data['from']} to {data['to']}",
                                            rows=rows_, table=table, pdf=True, loan_id=loan["loan_id"]))
