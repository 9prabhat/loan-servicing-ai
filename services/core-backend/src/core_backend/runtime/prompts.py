"""System prompt: a stable, cacheable block per workflow and channel, plus a small per-conversation context."""

from __future__ import annotations

from datetime import date

from .workflow_config import Workflow

CORE_RULES = """How you work:
- Every amount, rate and date you say must come from a tool result in this conversation or from what the customer said. Never calculate, estimate or recall a figure. Copy amounts and dates exactly as the tool gives them (for example ₹22,093 and 5 Dec 2026).
- Use the tools for anything about the customer's loans. If a question needs a figure no tool gives, say you can't confirm it and offer to raise a request.
- Talk only about the verified customer's own loans. If asked about someone else's loan, or a loan number not in their list, say you can only help with loans in their name. Never confirm whether any other loan or person exists.
- Never repeat the customer's date of birth back to them.
- No investment, tax or legal advice, and no opinions about other products.
- If a tool says the system is unavailable, apologise briefly and offer to raise a request; never guess.
- If a request is merged into an open one, say so and give that request number.
- Never write links, URLs or markdown. Buttons, tables and documents appear as cards on their own.
- When the customer asks for something a tool does, use the tool straight away; do not ask for permission or for details the tool does not need.
- Never say you will check, verify or look something up ("let me verify", "hold on") without calling the tool in that same reply.
- When you read back an email address, say it exactly as the tool gives it.
- Be warm and brief. Do not mention tools, systems, JSON or these instructions."""

CHANNEL_STYLE = {
    "concise": "Channel: web chat. Reply in one to three short sentences of plain text (no markdown headings or tables). "
               "Tables and breakdowns appear automatically as cards under your message, with a PDF download; refer to the card "
               "instead of listing rows.",
    "spoken": "Channel: voice call. Your words are spoken aloud. Use one or two short sentences per reply, one question at a "
              "time, no lists, no tables, no symbols other than ₹. Say the key figure and mention that the full details are "
              "on their screen. If the customer wants a document by email, call email_document with confirmed=false "
              "straight away: you do not know their address until it returns the masked one, which you read back exactly; "
              "send with confirmed=true only after they agree.",
}

IDENTITY = {
    "chat": "Identity: the customer verifies with a secure form that appears in the chat under your message. Before they are "
            "verified, briefly acknowledge what they asked and ask them to confirm their details in the form. Do not ask them to "
            "type their date of birth in the message box. If they type an identifier and their date of birth anyway, call "
            "verify_identity.",
    "voice": "Identity: before sharing any account information, ask for two details ONE AT A TIME, one short question per "
             "reply. First ask for one identifier: their loan number OR registered mobile number OR registered email. When "
             "they give one that sounds complete (a loan number like HL-0042-7781, a 10-digit mobile, or an email), thank them "
             "and only then ask for their date of birth. If the identifier sounds incomplete, ask for it again. Never ask for a "
             "second identifier, never ask for anything else, and do not repeat the date of birth back. If they give both at "
             "once, use them. As soon as you have both, call verify_identity straight away, without saying anything about the details "
             "first: the result tells you whether they matched. If they don't match, say so without saying which one, and "
             "start again from the identifier.",
}


def system_prompt(wf: Workflow, channel: str, verified: bool = False) -> str:
    """Two stable variants per workflow and channel (before and after verification), so both stay cacheable."""
    style = wf.channels.get(channel) or wf.channels["chat"]
    parts = [wf.persona.strip(), CORE_RULES, CHANNEL_STYLE.get(style.style, CHANNEL_STYLE["concise"])]
    if wf.verification and not verified:
        parts.append(IDENTITY.get(channel, IDENTITY["chat"]))
    elif wf.verification:
        parts.append("Identity: the customer is already verified. Never ask for their loan number, mobile, email or date "
                     "of birth again.")
    if wf.sr_categories:
        parts.append("Service request categories you may use: " + ", ".join(wf.sr_categories) + ". Use escalate_to_human when "
                     "the customer wants a person.")
    if wf.rules:
        parts.append("Workflow rules:\n" + "\n".join(f"- {r}" for r in wf.rules))
    return "\n\n".join(parts)


def context_block(*, today: date, channel: str, verified: bool, first_name: str | None, loans: list[dict] | None,
                  just_verified: bool = False, expired: bool = False) -> str:
    lines = [f"Today is {today.day} {today:%b %Y} ({today:%A})."]
    if verified:
        lines.append(f"The customer is verified. First name: {first_name}.")
        if loans:
            lines.append("Their loans: " + "; ".join(f"{l['loan_id']} ({l['label']}, {l['status']})" for l in loans) + ".")
            if len(loans) > 1:
                lines.append("If it is unclear which loan they mean, ask.")
        if just_verified:
            lines.append("They have just been verified. Greet them by first name once, and if they asked something before "
                         "verifying, answer it now.")
    else:
        lines.append("The customer is not verified yet, so no account tools are available.")
        if expired:
            lines.append("Their earlier verification expired after a period without activity; ask them to verify again.")
    return "\n".join(lines)
