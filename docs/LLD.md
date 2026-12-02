# Low-level design

This document explains how the Workflow Runtime turns a message into a grounded reply, what each tool does, and the rules for identity, money, retries and errors. File paths refer to the layout below.

## Repository layout

```
loan-servicing-ai/
├── services/
│   ├── core-backend/src/core_backend/
│   │   ├── main.py · config.py · database.py · models.py · clock.py · telemetry.py
│   │   ├── runtime/          loop.py · registry.py · executor.py · gate.py · cards.py · workflow_config.py · context.py · prompts.py
│   │   ├── workflows/        loan_servicing.yaml · collections.yaml
│   │   ├── tools/            identity.py · loans.py · foreclosure.py · statements.py · service_requests.py · documents.py · collections.py
│   │   ├── finance/          money.py · amortisation.py · foreclosure.py · policy.py   (pure, no I/O)
│   │   ├── identity/         service.py · normalise.py
│   │   ├── integrations/     lms.py · crm.py · payments.py · email.py · http.py
│   │   │   └── llm/          base.py · anthropic.py · openai.py · gemini.py · stub.py · catalog.py
│   │   ├── documents/        pdf.py
│   │   ├── insights/         service.py · jobs.py
│   │   ├── api/              customer.py · voice.py · admin/ (loans, customers, requests, conversations, metrics, traces, models)
│   │   └── seed.py
│   └── mock-enterprise/src/mock_enterprise/
│       ├── main.py · faults.py · database.py
│       └── lms/ · crm/ · payments/      (router · schemas · models · service)
├── apps/customer-web · apps/admin-portal
├── packages/contracts      OpenAPI specs exported from both services
├── eval/                   journeys/*.yaml · run.py · load/run_load.py · load/k6.js
├── deploy/ · scripts/      nginx and Postgres init for compose; dev helpers used by the Makefile
└── docs/
```

## Workflow config

```yaml
id: loan_servicing
version: 4
greeting: disclosure_ai_and_recording
channels:
  chat:  { style: concise }
  voice: { style: spoken, filler_after_ms: 700 }
verification:
  identify_by: [loan_number, mobile, email]
  confirm: [date_of_birth]
  max_tries: 3
  lock_minutes: 30
  idle_minutes: 15
tools:
  - get_loans
  - get_loan_summary
  - get_emi_schedule
  - get_payments
  - quote_foreclosure
  - get_statement
  - get_service_requests
  - create_service_request
  - escalate_to_human
channel_tools:
  voice: [email_document]
sr_categories: [payment_not_reflecting, charge_dispute, noc_request, contact_change, foreclosure_letter, callback]
insights:
  fields: {}
```

`verify_identity` is supplied by the runtime to every workflow with a `verification` block, which is why the tool tables below count it. `collections.yaml` lists 6 shared tools plus `create_payment_link` and `record_promise_to_pay`, the request categories `payment_dispute`, `hardship_request` and `settlement_request`, and the insights fields `ptp_date`, `ptp_amount` and `delay_reason`.

## The agent loop (`runtime/loop.py`)

```mermaid
flowchart TD
  A[Turn request] --> B{Conversation verified<br/>and not idle > 15 min?}
  B -- no --> C[Tools = verify_identity only]
  B -- yes --> D[Tools = workflow tools + channel tools]
  C --> E[Build system prompt: persona, rules, channel style, today, verified customer's loans]
  D --> E
  E --> F[Provider stream: history as text + new message]
  F --> G{Tool calls?}
  G -- yes --> H[Executor: validate, scope, timeout, idempotency, audit]
  H --> I[Emit tool_started / card events]
  I --> J{verify_identity matched?}
  J -- yes --> K[Start a fresh provider turn with the verified tool set]
  J -- no --> F
  K --> F
  G -- no --> L[Sentence buffer -> gate -> emit text]
  L --> M[Store messages, tool calls, spans; emit done]
```

Rules the loop enforces:

- **History is replayed as text.** Earlier turns are sent as plain user and assistant messages, with no thinking or tool blocks. Inside one turn the provider conversation is append-only. This keeps prompt caching effective and avoids editing any block a provider signed ([ADR 0013](adr/0013-history-as-text.md)).
- **Verification mid-turn starts a fresh provider turn.** When `verify_identity` matches, the tool list and system prompt change, so the loop ends that provider turn and starts a new one with the verified tool set and the customer's pending question.
- **At most 6 model calls per turn.** Beyond that the turn ends with an apology and a request offer.
- **Parallel tool calls run concurrently** and their results go back in one message.
- **Redaction.** Any user message that carried the date of birth is stored as `[identity details shared]`. The model never sees those values again in later turns.

## Tool registry and executor

A tool is a Python function with a Pydantic argument model:

```python
@tool(name="quote_foreclosure", kind="read", scope="customer", timeout_ms=2000,
      description="Amount to close a loan today, with the breakdown and validity.")
async def quote_foreclosure(ctx: TurnContext, args: LoanArgs) -> ToolResult:
    loan = await ctx.lms.get_loan(args.loan_id, customer_id=ctx.customer_id)
    rows = await ctx.lms.get_schedule(args.loan_id)
    quote = finance.foreclosure_quote(loan, rows, await ctx.lms.get_charges(args.loan_id), ctx.today)
    return ToolResult(data=quote.as_dict(), card=cards.foreclosure(quote))
```

The executor, for every call:

1. Validates arguments against the model's JSON schema (`additionalProperties: false`).
2. Checks scope: a `customer` tool needs a verified conversation; the customer comes from the conversation, never from arguments. A loan the customer does not own returns "not found", the same as a missing loan.
3. Runs it under its timeout, inside its own span.
4. For `action` tools, builds an idempotency key from conversation, tool and canonical arguments. A repeat returns the stored result instead of acting twice.
5. Writes a `tool_calls` row (arguments with identifiers masked, result, status, latency) and, for actions, an `audit_log` row.

## Tool catalogue

| Tool | Kind | Arguments | Returns | Servicing | Collections |
|---|---|---|---|---|---|
| `verify_identity` | check | identifier, date_of_birth | `matched` + first name, or `not_matched` + tries left, or `locked` + minutes | ● | ● |
| `get_loans` | read | — | loans of the verified customer: id, product, last 4, status | ● | ● |
| `get_loan_summary` | read | loan_id | EMI, next due date, principal outstanding, EMIs left, overdue amount, rate | ● | ● |
| `get_emi_schedule` | read | loan_id | remaining instalments (principal, interest, balance) + **schedule card** | ● | – |
| `get_payments` | read | loan_id, since | payments with date, amount, mode, UTR; unpaid instalments | ● | ● |
| `quote_foreclosure` | read | loan_id | foreclosure breakdown, total, valid until + **foreclosure card** | ● | – |
| `get_statement` | read | loan_id, from, to (default: this financial year) | opening and closing balance, EMIs paid, principal and interest paid + **statement card** | ● | – |
| `get_service_requests` | read | sr_id or status | requests with timeline and resolution notes | ● | – |
| `create_service_request` | action | loan_id, category, description, priority | request number, SLA; merged if an open one exists + **request card** | ● | ● |
| `escalate_to_human` | action | reason, loan_id | callback request with conversation summary + **request card** | ● | ● |
| `email_document` | action (voice only) | document, loan_id, confirmed | first call: masked email to read back; with `confirmed=true`: sends the PDF | ● | – |
| `create_payment_link` | action | loan_id, amount | link, amount, expiry + **payment card** | – | ● |
| `record_promise_to_pay` | action | loan_id, ptp_date, amount, delay_reason | promise recorded (date within 30 days) | – | ● |

Totals: **11** tools for servicing and **8** for collections, both counting `verify_identity`.

## Grounding gate (`runtime/gate.py`)

Each sentence is held until its figures are checked:

| Figure | Recognised as | Matches when |
|---|---|---|
| Amount | `₹22,093`, `₹22,33,947.60`, `Rs 590` | equal to a fact, or equal after rounding the fact to the rupee |
| Percentage | `8.75%` | equal to a rate in the facts |
| Date | `5 Dec 2026`, `5 December`, `30 Nov`, `2026-12-05` | day and month (and year if given) equal a fact date |

The gate checks that each figure exists among the facts, not which event it describes: a reply can attach a real date to the wrong event. That is why tables, breakdowns and resolution notes are shown in cards built in code, and the spoken or written reply only summarises them.

**Facts** are every value in this conversation's tool outputs, figures the customer stated themselves, and today's date. Sentence boundaries ignore decimal points and abbreviations. A failing sentence and the rest of that reply are dropped, replaced with "I couldn't confirm that figure, so I won't guess. I can raise a request for the team to check.", and counted as a gate refusal in metrics. The gate adds latency only to the first sentence; later sentences are checked while earlier ones are spoken.

## Cards (`runtime/cards.py`)

A tool may return a card: `{card_id, kind, title, rows | table, actions, pdf_url}`. Kinds: `loan_summary`, `emi_schedule`, `statement`, `foreclosure`, `service_request`, `payment_link`. The table is built in code from the tool's rows, so it never passes through the model. Cards are stored in `chat_cards`, sent as an SSE `card` event, and rendered by kind in the widget. The PDF route renders the same payload with fpdf2 when tapped and does not store the file.

## Identity algorithm (`identity/`)

1. Classify the identifier: loan number (`XX-0000-0000`), email (contains `@`), or mobile (10 digits after removing spaces and a `+91` or `0` prefix).
2. Hash it (SHA-256 of the normalised value). Refuse if the hash has 3 mismatches in the last 30 minutes (locked across conversations).
3. Look up the customer in the LMS. Not found is treated exactly like a mismatch.
4. Date of birth must match exactly (formats accepted: `1989-08-14`, `14/08/1989`, `14-08-1989`, `14 Aug 1989`, `14 August 1989`; month-first `08/14/1989`, as speech-to-text writes it, only when day-first is impossible).
5. Record an `identity_checks` row with the outcome only. Reply generically.

The same function serves the `verify_identity` tool and `POST /v1/conversations/{id}/verify`.

## Finance (`finance/`)

| Calculation | Rule |
|---|---|
| EMI | P · r · (1+r)^n / ((1+r)^n − 1), r = annual rate / 12, rounded to the rupee |
| Schedule | interest = opening × r rounded to the paisa; principal = EMI − interest; the last instalment absorbs rounding so the balance closes at zero |
| Position | principal not yet due = closing balance of the last instalment due on or before today; overdue = unpaid instalments already due |
| Foreclosure | principal not yet due + interest since the last due date (actual/365) + overdue EMIs + unpaid charges + foreclosure charge by policy + 18% GST on that charge |
| Foreclosure charge | 0 for floating-rate loans to individuals for non-business use (RBI Pre-payment Charges Directions, 2025); otherwise the product's rate from the policy table |
| Statement | for a date range: opening and closing balance, EMIs due and paid, principal and interest paid, charges, payments |
| Late charge | flat ₹500 + 18% GST per overdue EMI, never compounded |

All arithmetic is `Decimal`; amounts are integer paise in the database and two-decimal strings on the wire.

## SSE event protocol (`POST /v1/agent/turns`)

| Event | Data | When |
|---|---|---|
| `turn` | `{turn_id, trace_id}` | first |
| `tool_started` | `{call_id, tool}` | a tool starts; voice uses it to time the filler |
| `tool_finished` | `{call_id, tool, status, ms}` | a tool ends |
| `card` | card object | a tool returned a card |
| `verified` | `{first_name}` | identity matched in this turn |
| `text` | `{text}` | one gated sentence |
| `notice` | `{kind: "gate_refusal" \| "tool_error"}` | a sentence was replaced, or a tool failed |
| `done` | `{turn_id, first_text_ms, total_ms, model}` | last |
| `error` | `{code, message}` | the turn failed |

## LLM provider interface (`integrations/llm/base.py`)

```python
class LLMProvider(Protocol):
    name: str
    def available(self) -> bool: ...                        # its key is set in the environment
    def start(self, *, model: str, system: str, history: list[ChatMessage],
              tools: list[ToolSpec], effort: str | None) -> ProviderTurn: ...
    async def complete_json(self, *, model: str, system: str, prompt: str, schema: dict) -> dict: ...

class ProviderTurn(Protocol):
    def stream(self) -> AsyncIterator[TextDelta | ToolCall | Finished]: ...  # one model request
    def add_tool_results(self, results: list[ToolResult]) -> None: ...      # append-only
```

| Provider | Client | Notes |
|---|---|---|
| OpenAI | `openai` SDK, streaming function calls | the model for chat and voice turns: `gpt-4o-mini` only, temperature 0.3 |
| DeepSeek | `openai` SDK against `https://api.deepseek.com` | reasoning tasks only (insights): `deepseek-flash`, `reasoning_effort` high, JSON output; never offered for turns |
| Anthropic | `anthropic` SDK, streaming | supported, not configured: effort per channel, server-side fallbacks, prompt caching |
| Bedrock | Anthropic SDK Bedrock client | offered when AWS credentials and region are set |
| Gemini | `google-genai` SDK, streaming function calls | model list from config |
| Stub | in-process, deterministic | rule-based intents and templates; used by tests, eval without keys, and load tests ([ADR 0014](adr/0014-stub-llm.md)) |

The catalogue offers only providers whose credentials are present. The admin's choice for each channel is stored in `settings` and read on every turn.

## Insights (`insights/`)

A background job runs when a call ends, or when a chat has been quiet for 10 minutes. It reads the transcript and tool calls and makes one structured-output call against the workflow's schema: summary, intents, sentiment at start and end, resolution, CSAT, feedback and workflow fields. With the stub provider it derives the same fields by rule. Insights never run on the reply path.

## Timeouts, retries and idempotency

| Call | Timeout | Retries | Write safety |
|---|---|---|---|
| LMS read | 2 s | 2, backoff 100 / 300 ms | n/a |
| LMS write (admin) | 2 s | none | admin API only |
| CRM create | 2 s | none | `Idempotency-Key`; merge into an open request on the same loan and category |
| Payments link | 2 s | none | `Idempotency-Key`; one open link per loan and amount |
| Email | 5 s | 1 on connection error | idempotency key per conversation, card and loan; at most 3 per conversation |
| LLM first token | 4 s | none | the turn fails fast with an apology |

## Error handling

| Failure | Customer sees | Recorded |
|---|---|---|
| Tool timeout or 5xx after retries | "I couldn't reach our loan system just now. I can raise a request so the team follows up." | span error, `tool_calls.status = error`, `notice` event |
| Tool validation error | the model is told the arguments were invalid and may retry once | `tool_calls.status = invalid` |
| Gate refusal | the safe line above | `notice` event, gate refusal counter |
| LLM error or timeout | "Sorry, I'm having trouble right now. Please try again in a moment." | span error, `error` event |
| Identity locked | "I couldn't verify you…" and a callback offer | `identity_checks` row |
