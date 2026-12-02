# API reference

Three callers talk to `core-backend`: customer-web (with a conversation token), the private voice service (with a short-lived voice token), and admin-portal (with an admin token). `core-backend` alone calls `mock-enterprise`. The full OpenAPI schema is served at `http://localhost:8000/docs` and `http://localhost:8100/docs`.

## Authentication

| Caller | Credential | Obtained from | Lifetime |
|---|---|---|---|
| customer-web | `Authorization: Bearer <conversation token>` | `POST /v1/conversations` | the conversation; verified scope ends after 15 minutes idle |
| PDF download | `?token=<conversation token>` (a link opened by the browser) | same | same, and only while verified |
| Voice service | `Authorization: Bearer <voice token>` (signed, bound to one conversation; carries `connect_by`) | `POST /v1/voice/sessions` | connect within 5 minutes; the token lasts 1 hour |
| admin-portal | `Authorization: Bearer <admin token>` (signed) | `POST /v1/admin/login` | 12 hours |
| core-backend → mock-enterprise | network-only in the POC (service token in production) | — | — |

## Customer API

| Route | Purpose |
|---|---|
| `POST /v1/conversations` | Start a conversation. Body `{workflow: "loan_servicing" \| "collections", channel: "chat" \| "voice"}`. Returns `{conversation_id, token, greeting}`. |
| `POST /v1/conversations/{id}/verify` | Identity check from the in-chat form. Body `{identifier, date_of_birth}`. Returns `{status: "matched", first_name}` or `{status: "not_matched", tries_left}` or `{status: "locked", retry_after_minutes}`. Same code path as the `verify_identity` tool. |
| `POST /v1/agent/turns` | Send a message. Body `{conversation_id, text, channel, event?}`. `event: "verified"` (no text) asks the agent to answer the question pending before the form check; `event: "call_started"` returns the spoken greeting. Response is an SSE stream (events below). At most 20 turns a minute per conversation. |
| `GET /v1/conversations/{id}` | Messages and cards, for reloading the widget. |
| `GET /v1/conversations/{id}/cards` | SSE stream of new cards. The widget keeps it open during a voice call so tables land in the chat panel. |
| `GET /v1/conversations/{id}/documents/{card_id}.pdf?token=…` | The PDF of a card. Needs the conversation token while verified. Rendered on request, not stored. |
| `POST /v1/conversations/{id}/feedback` | `{csat: 1-5, comment}` |
| `POST /v1/conversations/{id}/end` | Closes the conversation and starts insights. |
| `GET /v1/voice/availability` | `{available: bool}`: health of the configured voice service. Drives the call button. |
| `POST /v1/voice/sessions` | Creates or continues the conversation; returns `{conversation_id, voice_token, voice_url}`. |

### SSE events from `POST /v1/agent/turns`

```
event: turn          data: {"turn_id":"t_9c1d","trace_id":"4f2a…9c1d"}
event: tool_started  data: {"call_id":"c1","tool":"get_loan_summary"}
event: tool_finished data: {"call_id":"c1","tool":"get_loan_summary","status":"ok","ms":99}
event: card          data: {"card_id":"cd_7f3a","kind":"loan_summary","title":"Home loan ending 7781","rows":[["Next EMI","₹22,093"],…]}
event: text          data: {"text":"Your next EMI on the home loan ending 7781 is due on 5 Dec 2026."}
event: done          data: {"turn_id":"t_9c1d","first_text_ms":1210,"total_ms":1380,"model":"anthropic/claude-opus-5-5"}
```

Other events: `tool_finished {call_id, tool, status, ms}`, `verified {first_name}`, `notice {kind: "gate_refusal" | "tool_error"}`, `error {code, message}`. On chat, while the conversation is unverified, each turn ends with a `card` of kind `identity`: the in-chat form that posts to `/verify`.

## Voice bridge (called by the private voice service)

| Route | Purpose |
|---|---|
| `POST /v1/agent/turns` | Same endpoint as chat, `channel: "voice"`. Final transcript in, SSE out. |
| `POST /v1/conversations/{id}/events` | Transcript segments, interruptions with `spoken_text`, per-turn latency metrics. |
| `POST /v1/conversations/{id}/end` | Ends the call and starts insights. |

Details and payloads: [voice-agent-contract.md](voice-agent-contract.md).

## Admin API

| Route | Purpose |
|---|---|
| `POST /v1/admin/login` | `{username, password}` → admin token. Credentials from the server environment. |
| `GET POST /v1/admin/customers` · `GET PATCH /v1/admin/customers/{id}` | Customer list (search by name, mobile, email or ID; with each customer's loan count) and maintenance. `GET /customers/{id}` is the customer page: each loan with its position, totals across loans, and the customer's service requests and promises to pay (null if the CRM is down). Responses mask mobile, email, date of birth and father's name |
| `POST /v1/admin/customers/{id}/reveal` | `{field: mobile\|email\|dob\|father_name}` → that one value in full. Each reveal is written to the audit log first |
| `GET POST /v1/admin/loans` | List loans; create a loan. The EMI schedule is generated on save. |
| `GET /v1/admin/loans/preview?principal&annual_rate&tenure_months&first_due_date` | EMI, total interest and the first rows, for the live preview in Add loan |
| `POST /v1/admin/loans/import` | CSV import (`text/csv` body) with a row-level error report |
| `GET /v1/admin/loans/{id}` | Everything the loan page shows: terms, position, closure amount today, schedule, payments, charges, the customer (masked) with their other loans, and this loan's service requests and promises to pay (null if the CRM is down) |
| `POST /v1/admin/loans/{id}/payments` | Record a payment; it is applied to the oldest unpaid instalment |
| `GET /v1/admin/service-requests` · `GET PATCH /v1/admin/service-requests/{id}` | Queue, detail, status changes, resolution notes |
| `GET /v1/admin/conversations?workflow&status&customer_id` · `GET /v1/admin/conversations/{id}` | List (filterable by verified customer) and detail: transcript, tool calls, cards, identity checks, insights |
| `POST /v1/admin/conversations/{id}/insights` | Regenerate insights |
| `GET /v1/admin/metrics/latency?group=route\|tool\|integration\|model\|turn\|voice\|sql&window=15m\|1h\|6h\|24h\|7d` | p50, p95, p99, counts and errors |
| `GET /v1/admin/metrics/summary?window=24h` | Tiles: turns, conversations, gate refusals, errors, tokens per turn, first-text percentiles by channel |
| `GET /v1/admin/traces` | Recent turns with their trace ids |
| `GET /v1/admin/traces/{trace_id}` | Span tree for the waterfall view |
| `GET PUT /v1/admin/models` · `POST /v1/admin/models/test` | Providers offered (by key), selection per channel, a key and first-token test |
| `GET /v1/admin/promises-to-pay` | Promises recorded by the collections workflow |
| `GET /v1/admin/audit` | Audit log of admin changes and agent actions |

## mock-enterprise (called by core-backend adapters only)

| Route | Purpose |
|---|---|
| `GET /lms/customers/lookup?loan_number= \| mobile= \| email=` | The customer record for the identity check; read by the identity module only |
| `GET POST /lms/customers` · `GET PATCH /lms/customers/{id}` | Customer records |
| `GET /lms/loans?customer_id=` · `POST /lms/loans` | List a customer's loans; create a loan with its schedule |
| `GET /lms/loans/{id}` · `/schedule` · `/payments` · `/charges` | Loan, instalments with status, payments, charges |
| `POST /lms/loans/{id}/payments` · `POST /lms/loans/{id}/charges` | Record a payment or a charge |
| `POST /lms/import` · `POST /crm/import` | Bulk load used by the seed (exempt from injected latency) |
| `POST GET /crm/service-requests` · `GET PATCH /crm/service-requests/{id}` | Service requests; `POST` needs `Idempotency-Key` and merges into an open request on the same loan and category |
| `POST GET /crm/promises-to-pay` | Promises to pay |
| `POST /payments/links` · `GET /payments/links/{id}` | Payment links; `POST` needs `Idempotency-Key` |
| `GET POST /pay/{link_id}` | Mock pay page; paying records an LMS payment |
| `GET PUT /mock/config` | Read or change injected latency and fault rate live (demo and tests) |
| `GET /health` | Liveness |

Every mock-enterprise route except `/health` and the import routes adds a random delay (default 50–120 ms) and fails at a configurable rate, so retries and timeouts are exercised.

## Error format

```json
{ "error": { "code": "not_verified", "message": "Verify identity first." } }
```

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `invalid_request` | Body failed validation |
| 401 | `unauthorized` | Missing or wrong token |
| 403 | `not_verified` | Customer route needs a verified conversation |
| 404 | `not_found` | Unknown resource, or a resource the caller does not own |
| 409 | `conversation_ended` | Turn sent to an ended conversation |
| 423 | `identifier_locked` | Too many failed identity checks |
| 429 | `rate_limited` | Too many turns per minute on one conversation |
| 503 | `upstream_unavailable` | LMS, CRM or LLM unavailable after retries |
