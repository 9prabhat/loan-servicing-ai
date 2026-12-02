# 0008 · Details as cards in the chat; WhatsApp in phase 2

## Context
Customers ask for their EMI schedule, statements and request confirmations. WhatsApp delivery needs an approved business number and templates, and customers arriving from the website rarely have an open 24-hour window.

## Decision
In phase 1, tools return cards built in code from their rows: schedule, statement, foreclosure breakdown, request, payment link. Cards stream on the turn and render in the same chat window, with a PDF on tap that needs the verified conversation's token and is not stored. WhatsApp delivery (utility template with a document header, a mock outbox, delivery webhooks) moves to phase 2.

## Alternatives considered
- **WhatsApp in phase 1:** realistic for India, but blocked on business verification and template approval, and adds a second channel to secure.

## Consequences
- Nothing leaves the verified session in phase 1.
- Tables never pass through the model.
- Customers download PDFs themselves until phase 2.
