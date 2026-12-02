from __future__ import annotations

import asyncio

from ..finance import GST_RATE, foreclosure_quote, policy_for
from ..runtime import cards
from ..runtime.context import TurnContext
from ..runtime.registry import ToolResult, tool
from .common import LoanArgs, amt, dt, label, loan_rows, owned_loan


@tool(name="quote_foreclosure", kind="read",
      description="Amount to close (foreclose) a loan today: principal, interest accrued, overdue EMIs, charges, "
                  "foreclosure charge by policy with the reason, total and how long the quote is valid.")
async def quote_foreclosure(ctx: TurnContext, args: LoanArgs) -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    rows, charges = await asyncio.gather(loan_rows(ctx, loan["loan_id"]), ctx.lms.get_charges(loan["loan_id"]))
    q = foreclosure_quote(loan, rows, charges, ctx.today)
    data = {"loan_id": loan["loan_id"], "loan": label(loan), "as_of": dt(q.as_of), "valid_until": dt(q.valid_until),
            "total": amt(q.total), "principal_outstanding": amt(q.principal_outstanding),
            "interest_accrued": amt(q.accrued_interest), "interest_from": dt(q.interest_from),
            "overdue_emis": amt(q.overdue_emis), "overdue_count": q.overdue_count, "unpaid_charges": amt(q.unpaid_charges),
            "foreclosure_charge": amt(q.foreclosure_charge), "gst_on_foreclosure_charge": amt(q.gst_on_foreclosure_charge),
            "gst_rate": f"{GST_RATE * 100:.0f}%", "charge_reason": q.charge_reason,
            "after_payment": policy_for(loan["product"]).foreclosure_turnaround}
    rows_ = [[k, amt(v)] for k, v in q.lines] + [["Total to close", amt(q.total)]]
    return ToolResult(data, card=cards.card("foreclosure", f"Foreclosure quote · {label(loan)}",
                                            subtitle=f"As of {dt(q.as_of)} · valid until {dt(q.valid_until)}", rows=rows_,
                                            note=q.charge_reason, pdf=True, loan_id=loan["loan_id"]))
