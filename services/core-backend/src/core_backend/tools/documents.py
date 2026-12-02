"""email_document (voice only): two steps. Without `confirmed` it returns the masked address on file to
read back; with `confirmed=true` it sends the PDF to that address. Never to an address spoken on the call."""

from __future__ import annotations

from pydantic import Field
from sqlalchemy import func, select

from ..documents.pdf import render_card_pdf
from ..ids import new_id
from ..integrations.email import OutgoingEmail
from ..models import ChatCard, EmailMessage, ToolCall as ToolCallRow
from ..runtime.context import TurnContext
from ..runtime.registry import Args, ToolError, ToolResult, tool
from ..security import mask_email
from .common import label, owned_loan

MAX_EMAILS = 3


class EmailArgs(Args):
    document: str = Field(pattern=r"^(emi_schedule|statement|foreclosure)$", description="emi_schedule, statement or foreclosure")
    loan_id: str
    confirmed: bool = Field(default=False, description="True only after the customer confirmed the masked email you read back")


def spoken_email(masked: str) -> str:
    user, domain = masked.split("@", 1)
    return f"{user[0]}, ending {user[-1]}, at {domain.replace('.', ' dot ')}"


@tool(name="email_document", kind="action", idempotent_by=["document", "loan_id", "confirmed"], timeout_ms=8000,
      description="Email a PDF (EMI schedule, statement or foreclosure quote) to the customer's email address on file. "
                  "You do not know that address: call this first with confirmed=false and it returns the masked address "
                  "to read back exactly. After the customer agrees, call again with confirmed=true to send. Never say or "
                  "use an address the customer speaks.")
async def email_document(ctx: TurnContext, args: EmailArgs, idempotency_key: str = "") -> ToolResult:
    loan = await owned_loan(ctx, args.loan_id)
    customer = await ctx.lms.get_customer(ctx.customer_id)
    email = customer.get("email")
    if not email:
        raise ToolError("There is no email address on file. Offer to raise a contact_change request instead.")
    masked = mask_email(email)
    if not args.confirmed:
        return ToolResult({"status": "confirm_address", "email_masked": masked, "say_as": spoken_email(masked),
                           "next": "Read the address back and ask the customer to confirm before sending."})
    async with ctx.sessionmaker() as s:
        read_back = [r for r in (await s.execute(select(ToolCallRow).where(
            ToolCallRow.conversation_id == ctx.conversation_id, ToolCallRow.tool == "email_document",
            ToolCallRow.status == "ok"))).scalars() if (r.result or {}).get("status") == "confirm_address"]
        sent = (await s.execute(select(func.count()).select_from(EmailMessage).where(
            EmailMessage.conversation_id == ctx.conversation_id, EmailMessage.status == "sent"))).scalar_one()
    if not read_back:
        raise ToolError("Read the address on file back first: call email_document with confirmed=false, say the "
                        "masked address exactly as returned, and send only after the customer agrees.")
    if sent >= MAX_EMAILS:
        raise ToolError("The email limit for this conversation has been reached.")
    from . import foreclosure, loans, statements
    builder = {"emi_schedule": lambda: loans.get_emi_schedule(ctx, loans.ScheduleArgs(loan_id=loan["loan_id"])),
               "statement": lambda: statements.get_statement(ctx, statements.StatementArgs(loan_id=loan["loan_id"])),
               "foreclosure": lambda: foreclosure.quote_foreclosure(ctx, foreclosure.LoanArgs(loan_id=loan["loan_id"]))}
    doc = (await builder[args.document]()).card
    pdf = render_card_pdf(doc, customer_name=customer["name"])
    name = f"{args.document}-{loan['loan_id'][-4:]}.pdf"
    status, provider_id, err = "sent", None, None
    try:
        provider_id = await ctx.clients.email.send(OutgoingEmail(
            to=email, subject=f"Your {doc['title']}",
            text=f"Dear {customer['name'].split()[0]},\n\nAs requested on your call, please find attached the {doc['title']} "
                 f"for your {label(loan)}.\n\nRegards,\nLoan Services", attachment_name=name, attachment=pdf))
    except Exception as e:  # noqa: BLE001
        status, err = "failed", type(e).__name__
    async with ctx.sessionmaker() as s:
        s.add(ChatCard(card_id=doc["card_id"], conversation_id=ctx.conversation_id, kind=doc["kind"], payload=doc))
        s.add(EmailMessage(id=new_id("em"), conversation_id=ctx.conversation_id, card_id=doc["card_id"], document=args.document,
                           loan_id=loan["loan_id"], to_masked=masked, status=status, provider_msg_id=provider_id,
                           idempotency_key=idempotency_key or new_id("k"), error=err))
        await s.commit()
    ctx.cards.append(doc)   # the same document also appears on the caller's screen
    if status != "sent":
        raise ToolError("The email could not be sent just now. Offer to try later or raise a request.")
    return ToolResult({"status": "sent", "email_masked": masked, "document": doc["title"]}, audit_target=loan["loan_id"])
