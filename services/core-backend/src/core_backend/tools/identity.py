from __future__ import annotations

from pydantic import Field

from ..runtime.context import TurnContext
from ..runtime.registry import Args, ToolResult, tool


class VerifyArgs(Args):
    identifier: str = Field(description="ONE of: the loan number (like HL-0042-7781, also heard as HL 0042 7781 or "
                                        "HL00427781), the registered mobile number, or the registered email")
    date_of_birth: str = Field(description="Date of birth as the customer said it, e.g. 14 August 1989 or 14/08/1989")


@tool(name="verify_identity", kind="check", scope="public", timeout_ms=3000,
      description="Confirm who the customer is before any account information is shared. Call it once you have "
                  "both details: one identifier and the date of birth. The reply never says which detail did not match.")
async def verify_identity(ctx: TurnContext, args: VerifyArgs) -> ToolResult:
    v = ctx.workflow.verification
    res = await ctx.clients.identity.verify(conversation_id=ctx.conversation_id, identifier=args.identifier,
                                            date_of_birth=args.date_of_birth,
                                            channel=ctx.channel, max_tries=v.max_tries, lock_minutes=v.lock_minutes)
    await ctx.clients.identity.redact_messages(ctx.conversation_id, args.date_of_birth)
    if res["status"] == "matched":
        ctx.customer_id, ctx.customer_first_name = res["customer_id"], res["first_name"]
        return ToolResult({"status": "matched", "first_name": res["first_name"]})
    if res["status"] == "locked":
        return ToolResult({"status": "locked", "retry_after_minutes": res["retry_after_minutes"],
                           "say": "The details could not be verified, so checks are paused for this identifier. Say they can "
                                  "try again after retry_after_minutes minutes. Do not offer a callback or anything that "
                                  "needs a verified customer."})
    return ToolResult({"status": "not_matched", "tries_left": res["tries_left"],
                       "say": "The details don't match our records. Do not say which detail was wrong. Ask them to try again."})
