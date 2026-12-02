# Data model

`core-backend` stores conversations and their evidence; it stores no loan data. The LMS and CRM in `mock-enterprise` are the systems of record. In the demo both live in one Postgres server as separate databases; tests use SQLite.

Money is stored as integer paise, handled as `Decimal` in code, and sent as two-decimal strings over HTTP. Interest rates are stored in basis points.

## core (core-backend)

```mermaid
erDiagram
  conversations ||--o{ messages : has
  conversations ||--o{ tool_calls : has
  conversations ||--o{ identity_checks : has
  conversations ||--o{ chat_cards : has
  conversations ||--o{ email_messages : has
  conversations ||--o| conversation_insights : has
  conversations ||--o{ voice_turn_metrics : has
  conversations ||--o{ turns : has
  chat_cards ||--o{ email_messages : "sent as"
  tool_calls ||--o| chat_cards : produces

  conversations {
    string id PK
    string workflow_id
    int workflow_version
    string channel
    string status
    string customer_ref "set when verified"
    string customer_first_name
    datetime verified_at
    string identifier_type
    string llm_provider
    string llm_model
    datetime started_at
    datetime last_activity_at
    datetime ended_at
    string end_reason
    bool used_voice
  }
  messages {
    string id PK
    string conversation_id FK
    string turn_id
    string role
    string channel
    text text
    bool redacted
    text spoken_text "voice only"
    datetime created_at
  }
  tool_calls {
    string id PK
    string conversation_id FK
    string turn_id
    string tool
    json args_redacted
    json result
    string status
    text error
    int latency_ms
    string idempotency_key
  }
  turns {
    string id PK
    string conversation_id FK
    string channel
    string trace_id
    string model
    int first_text_ms
    int total_ms
    int llm_calls
    int tool_calls
    int gate_refusals
    int input_tokens
    int output_tokens
    int cache_read_tokens
    string status
  }
  identity_checks {
    string id PK
    string conversation_id FK
    string identifier_type
    string identifier_hash
    string outcome "matched | mismatch | locked"
    int try_no
    string channel
    datetime at
  }
  chat_cards {
    string card_id PK
    string conversation_id FK
    string tool_call_id FK
    string kind
    json payload
    datetime pdf_downloaded_at
  }
  email_messages {
    string id PK
    string conversation_id FK
    string card_id FK
    string document
    string loan_id
    string to_masked
    string idempotency_key UK
    string status
    string provider_msg_id
    datetime sent_at
  }
  conversation_insights {
    string conversation_id PK
    text summary
    json intents
    string sentiment_start
    string sentiment_end
    string resolution
    int csat
    text feedback
    json workflow_fields
  }
  voice_turn_metrics {
    string turn_id PK
    string conversation_id FK
    int stt_ms
    int llm_ttfb_ms
    int tts_ttfb_ms
    int e2e_ms
    bool interrupted
  }
```

`turns` holds one row per agent turn (latency, model, LLM and tool calls, gate refusals, tokens); the Performance tab and the cost estimate read it. Also in core: `spans` (span_id, trace_id, parent_id, name, kind, start_at, duration_ms, attrs, status), `settings` (key, value, updated_at, updated_by), `audit_log` (at, actor, action, target, detail).

## lms and crm (mock-enterprise)

```mermaid
erDiagram
  customers ||--o{ loans : holds
  loans ||--o{ instalments : "scheduled as"
  loans ||--o{ payments : receives
  loans ||--o{ charges : levies
  loans ||--o{ service_requests : about
  service_requests ||--o{ sr_events : "history"
  loans ||--o{ promises_to_pay : has
  loans ||--o{ payment_links : has

  customers {
    string customer_id PK
    string name
    string mobile UK
    string email
    date dob
    string father_name
    string city
  }
  loans {
    string loan_id PK
    string customer_id FK
    string product "PL | HL | AL"
    string purpose "personal | business"
    int principal_paise
    int annual_rate_bps
    string rate_type "fixed | floating"
    int tenure_months
    int emi_paise
    date disbursed_on
    date first_due_date
    string status
  }
  instalments {
    string loan_id PK
    int n PK
    date due_date
    int opening_paise
    int emi_paise
    int interest_paise
    int principal_paise
    int closing_paise
  }
  payments {
    string payment_id PK
    string loan_id FK
    date paid_on
    int amount_paise
    string mode
    string utr
    int applied_to_n
  }
  charges {
    string id PK
    string loan_id FK
    string kind "bounce | late_payment | penal"
    int amount_paise
    int gst_paise
    date levied_on
    string status "unpaid | paid | waived"
  }
  service_requests {
    string sr_id PK
    string customer_id
    string loan_id
    string category
    string priority
    string status
    text description
    text resolution_note
    datetime sla_due_at
    string created_via
    string source_conversation
    string idempotency_key UK
    datetime created_at
    datetime resolved_at
  }
  sr_events {
    string id PK
    string sr_id FK
    datetime at
    string actor
    string from_status
    string to_status
    text note
    string idempotency_key UK "merged repeats"
  }
  promises_to_pay {
    string id PK
    string loan_id FK
    string customer_id
    date ptp_date
    int amount_paise
    text delay_reason
    string status "open | kept | broken"
    string source_conversation
    string idempotency_key UK
  }
  payment_links {
    string link_id PK
    string loan_id FK
    int amount_paise
    datetime expires_at
    string status "open | paid | expired"
    string idempotency_key UK
    string payment_id "set when paid"
  }
```

An instalment's status (`paid`, `overdue`, `due`) is derived on read: `paid` when a payment is applied to it, `overdue` when its due date has passed unpaid, otherwise `due`.

Service request states: `new → assigned → in_progress → resolved → closed`, with `pending_customer` as a side state of `in_progress` and a reopen path from `resolved` within 7 days.

## Personal data

| Data | Where | Classification | Handling |
|---|---|---|---|
| Name, mobile, email, city | lms.customers | Personal | Masked to last 4 digits in logs, spans and admin lists |
| Date of birth | lms.customers | Verification secret | Read only by the identity module; never sent to the model, never stored in core |
| Identifier the customer typed | core.identity_checks | Personal | Stored as a SHA-256 hash only |
| Transcript | core.messages | Personal | Any message that carried the date of birth is stored as `[identity details shared]` |
| Loan and payment figures | lms, core.tool_calls, core.chat_cards | Financial | Retained with the conversation |
| API keys | server environment | Secret | Never in the database, logs or browser |

## Retention (POC defaults, configurable)

| Data | Kept for |
|---|---|
| Conversations, messages, tool calls, cards, insights | 180 days |
| Spans and metrics | 14 days |
| Identity checks | 90 days |
| PDFs | not stored; rendered on request |
| Audit log | 1 year |

Production retention follows the lender's DPDP Act policy; see [SECURITY.md](SECURITY.md).
