# 0009 · Email from voice calls, only to the email on file

## Context
On a call, a schedule or statement cannot be read out usefully. Callers ask for it to be sent.

## Decision
`email_document` is available on the voice channel only. Its first call returns the masked email on file for the agent to read back; only a second call with `confirmed=true` sends the PDF. It never sends to an address spoken on the call: spoken addresses are often misheard, and a new address is a contact change, which needs a stronger check. At most 3 emails per conversation, idempotent per card. SMTP in production; Mailpit catches every email in the demo. The PDF is not password protected in phase 1, by the user's decision; phase 2 adds the format Indian lenders use (first four letters of the name + DDMM of birth).

## Alternatives considered
- **Any address the caller gives:** misdirection risk.
- **Password-protected PDF now:** deferred to phase 2.

## Consequences
- Anyone with access to the mailbox can open the PDF until phase 2.
- With no email on file, the card stays in the chat panel.
