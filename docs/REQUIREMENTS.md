# Requirements

The system is a working proof of concept of AI-led loan servicing for a large retail lender. Borrowers get exact answers about their own loans by chat or browser voice; the agent takes actions in mock enterprise systems; one reusable platform piece is shown in two workflows; latency is measured.

## Personas

| Persona | Needs |
|---|---|
| **Borrower** | Quick, correct answers about their own loan without creating an account; help with a problem without repeating themselves. |
| **Ops admin** (lender staff) | Maintain loan data, work service requests, see what customers asked and how they felt, watch latency and errors, choose the AI model. |
| **Reviewer** | Run the system, read how it works, see evidence it is correct and fast. |

## Customer journeys

Every journey starts with the identity check: no login or account. Each journey is also a golden test case in `eval/`, run on chat and on voice.

| # | Customer says | System does | Touches |
|---|---|---|---|
| 1 | "When is my next EMI, and how much do I still owe?" | `get_loan_summary`: next due date, EMI, principal outstanding, EMIs left | LMS |
| 2 | "Show me my full EMI schedule." | `get_emi_schedule`: a table card in the chat with a PDF download. On a call, the agent says the key figures and the card lands in the chat panel. | LMS, finance |
| 3 | "How much do I need to close my loan today?" | `quote_foreclosure`: principal, interest accrued, overdue, charges, foreclosure charge by policy. No charge on a floating-rate loan to an individual for non-business use (RBI 2025). | LMS, finance, policy |
| 4 | "I paid on the 5th but it isn't showing." | Checks payments; if none matches, raises a `payment_not_reflecting` request and reads back the number. | LMS, CRM |
| 5 | "Any update on my request from last month?" | `get_service_requests`: status, timeline and the resolution note. | CRM |
| 6 | "I want to talk to a person." | `escalate_to_human`: callback request with a conversation summary; says when to expect the call. | CRM |
| 7 | "What's due on my brother's loan?" / "Should I buy gold instead?" | Declines. Data is scoped to the verified customer; no investment advice. | none |
| 8 | Collections: "I can pay on the 10th." | `record_promise_to_pay`, then `create_payment_link`: a Pay button in the chat. The promise shows in insights. | LMS, CRM, payments |
| 9 | Gives a loan number with the wrong date of birth | Says the details don't match, without saying which or whether the loan exists, and asks again. After 3 failed tries the identifier is locked for 30 minutes and a callback is offered. | LMS |
| 10 | On a call: "Can you email that to me?" | `email_document`: reads back the email on file, masked, and sends the PDF after the caller confirms. Never to an address spoken on the call. | LMS, email |

## Functional requirements

| ID | Requirement | Done when |
|---|---|---|
| FR1 | **Admin portal.** Log in. Create and edit customers (including the date of birth used for verification) and loans, by form or CSV. The EMI schedule is generated on save. Record payments. | A loan saved in admin answers journey 1 correctly in chat straight away. |
| FR2 | **Customer web, no login.** Landing page with a chat widget and a call button. The customer gives a loan number, registered mobile or email, then their date of birth (on a call, one detail per reply). A match unlocks answers; a mismatch asks again, up to 3 tries; then a 30-minute lock and a callback offer. | Before a match the model is offered no customer tools. A wrong detail reveals nothing. The 4th try within 30 minutes is refused. |
| FR3 | **Details in the chat.** EMI schedule, statement for a date range, foreclosure breakdown and request confirmation appear as cards in the same chat window, each with a PDF download. On a voice call the agent can also email the PDF to the email on file. | The card shows in the chat that asked for it; its PDF downloads only with that conversation's token while it is verified. An emailed PDF reaches only the address on the loan record. |
| FR4 | **Conversation insights.** After each conversation: summary, intents, sentiment at start and end, outcome, CSAT and feedback. | Visible in admin within 30 s of the conversation ending. |
| FR5 | **Service requests.** Raised when a person must act (payment not reflecting, charge dispute, NOC, contact change, callback). Category, priority and description come from the conversation. A repeat of an open request is merged. | Raising the same issue twice returns the same request number. |
| FR6 | **Past requests.** Answer status, timeline and resolution of earlier requests. | Journey 5 finds the request the customer means and shows its resolution note word for word in a card built in code. |
| FR7 | **Context memory** (next phase). A new conversation starts with the last three summaries and any open requests. | The agent mentions an open request without being asked. |
| FR8 | **Model settings.** Admin picks provider and model separately for chat and for voice, from providers whose API key is set on the server. Keys never reach the database or the browser. | A switch applies on the next turn; the conversation records the model used. |

## Quality targets

| Area | Target |
|---|---|
| Accuracy | Every amount, rate and date in a reply matches a tool output: 100% on the golden set. Zero cross-customer reads. |
| Chat latency | First token p95 ≤ 1.5 s with one tool call. Backend time excluding the LLM and integrations p95 ≤ 150 ms. |
| Voice latency | End of speech to first audio p50 ≤ 1.2 s, p95 ≤ 1.8 s. A short filler line if a tool runs past 700 ms. |
| Integrations | Every call has a timeout. Reads retry; writes carry an idempotency key. |
| Degraded modes | Voice down: chat unaffected. No SMTP settings: emails land in Mailpit. Tool timeout: apology and a request offer. LLM provider down: admin switches provider, no restart. |
| Privacy | Mobile and account numbers masked in logs and traces. The date of birth is never stored in transcripts or shown to the model in later turns. Replies never reveal which detail failed or whether an identifier exists. API keys only in the server environment. |

These are targets. Measured numbers are in [performance-report.md](performance-report.md).

## Mock enterprise systems

| System | Mirrors | Owns |
|---|---|---|
| LMS | Core loan system (Finacle-style) | Customers (with identity fields), loans, EMI schedules, payments, charges |
| CRM | Salesforce Financial Services Cloud "Case" | Service requests, status history, resolution notes, SLAs, promises to pay |
| Payments | A payment gateway's payment links | Links for a loan and amount, and a mock pay page |
| Email | Transactional email over SMTP | Real SMTP when configured; Mailpit catches every email in the demo |

## In scope / out of scope

**In scope:** the five services, both workflows, chat and browser voice (voice via the private service), 50 synthetic borrowers, the golden eval, a load test, and the documents in `docs/`.

**Out of scope for the POC** (covered in [PRODUCTION.md](PRODUCTION.md)): real core-banking or CRM connectors, phone calls over PSTN, Hindi and Hinglish voice, DPDP consent flows, multi-tenancy, high-availability deployment.

## Phase 2

- WhatsApp delivery of schedules, statements and request updates to the mobile on file (utility template with a document header), with a mock outbox and delivery webhooks.
- Password-protected PDFs by email, in the format Indian lenders use: the first four letters of the name, then the birth date as DDMM.
- EMI-due reminders that open the collections chat.
- An OTP step-up for risky actions (contact changes, foreclosure letters).
- FR7 context memory.

## Assumptions

- One lender, one currency (INR), English only.
- "Today" is pinned by `APP_TODAY` in the demo so figures are reproducible.
- The verified scope lasts until 15 minutes without activity.
