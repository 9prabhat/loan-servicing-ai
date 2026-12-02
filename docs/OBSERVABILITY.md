# Observability

Every turn produces one trace: the turn span, each LLM call, each tool, and the HTTP and SQL calls under them. Spans are written to Postgres by the OpenTelemetry SDK and read back by the admin Performance tab and trace view. In production the same SDK exports to a collector instead ([ADR 0006](adr/0006-otel-to-postgres.md)).

## What is recorded

| Signal | Emitted by | Key attributes |
|---|---|---|
| `http.server` span per request | ASGI middleware | route template, status, duration |
| `agent.turn` span | runtime loop | conversation, workflow, channel, model, first_text_ms, tool count, gate refusals |
| `llm.call` span | provider adapter | provider, model, ttft_ms, input and output tokens, cache read tokens, stop reason |
| `tool.<name>` span | executor | status, latency, idempotency hit |
| `http.client <system>` span | integration clients | system (lms, crm, payments, smtp), route, status, retry count |
| `db.query` span | SQLAlchemy cursor events | statement type and table, duration (no parameter values) |
| Voice turn metrics | voice service via `/events` | STT, LLM TTFB, TTS TTFB, end to end, interrupted |
| Structured logs | all services | JSON lines with `trace_id`; identifiers masked |

Trace context crosses services in the W3C `traceparent` header, including from the voice service, so a voice turn is one trace from audio to reply.

## Admin views

| View | Shows |
|---|---|
| Performance | p50, p95 and p99 over time for chat first sentence, voice end to end, backend overhead; tables by route, tool, integration and model; error rate; gate refusals |
| Trace | Waterfall for one turn: turn → LLM calls → tools → HTTP and SQL, with timings |
| Conversation | Transcript, tool calls with latency, cards, identity check outcomes, insights, a link to each turn's trace |
| Execution log | Recent structured log lines with trace links |

## Alerts proposed for production

| Alert | Condition | Why |
|---|---|---|
| Voice latency | voice end to end p95 > 1.8 s for 10 minutes | Callers notice silence first |
| Tool errors | any tool error rate > 2% for 5 minutes | An integration is failing |
| Gate refusals | > 1% of turns in 15 minutes | The model or a prompt change is producing unsupported figures |
| Identity locks | lock rate doubles against the weekly baseline | Possible guessing attack |
| LLM errors | provider error rate > 5% for 5 minutes | Switch provider |
| Insights backlog | queue older than 5 minutes | Admin data going stale |

## What is deliberately not logged

Date of birth, full mobile and account numbers, email addresses, API keys, SQL parameter values, and PDF contents.
