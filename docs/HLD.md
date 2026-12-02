# High-level design

Every customer turn, chat or voice, runs through one Workflow Runtime in `core-backend`. The private voice service only turns audio into text and back. Exact answers come from typed tools that read the loan system and from plain finance code; the model chooses the tool and phrases the answer, and a grounding gate checks every figure before the customer sees it.

## System context

```mermaid
flowchart LR
  subgraph Customer
    B["Customer browser<br/>customer-web: chat, cards, call button"]
  end
  subgraph Private["Private, not in this repo"]
    V["Voice service<br/>Pipecat + SmallWebRTC<br/>turn end, STT, TTS, barge-in"]
  end
  O["Ops staff<br/>admin-portal"]
  subgraph Core["core-backend (FastAPI)"]
    RT["Workflow Runtime<br/>loop, tools, actions, gate"]
    ID["Identity check"]
    FIN["Finance + policy rules"]
    CARDS["Cards + PDF"]
    INS["Insights (after the conversation)"]
    TEL["Telemetry (OTel spans)"]
  end
  LLM["LLM providers<br/>Anthropic, OpenAI, Gemini, Bedrock, stub"]
  ME["mock-enterprise<br/>LMS, CRM, payments<br/>latency + faults"]
  MAIL["Email (SMTP)<br/>Mailpit in the demo"]
  PG[("Postgres<br/>core, lms, crm")]
  WA["WhatsApp (phase 2)"]

  B -- "chat: SSE + REST" --> Core
  B -- "WebRTC audio" --> V
  V -- "text turns, SSE reply" --> Core
  O -- "REST" --> Core
  Core -- "stream + tool calls" --> LLM
  Core -- "HTTP, timeouts, retries" --> ME
  Core -- "SMTP" --> MAIL
  Core -- "SQL" --> PG
  ME -- "SQL" --> PG
  Core -. "later" .-> WA
```

## Services

| Service | Responsibility | Owns data | Stack |
|---|---|---|---|
| `customer-web` | Landing page, chat widget, identity forms, cards, PDF download, call button | none | React + Vite + TypeScript, Pipecat JS client |
| `admin-portal` | Loans and payments, service requests, conversations and insights, Performance tab, trace view, model settings | none | React + Vite + TypeScript |
| `core-backend` | Workflow Runtime for chat and voice, identity, finance, cards and PDFs, email, insights, telemetry, admin and customer APIs | conversations, messages, tool calls, cards, insights, spans, settings, audit | Python 3.12, FastAPI, SQLAlchemy, Postgres |
| `mock-enterprise` | Systems of record: LMS, CRM, payment links. Injected latency and failures. | customers, loans, schedules, payments, charges, service requests, promises to pay, payment links | FastAPI, own schemas |
| Voice service (private) | WebRTC audio, voice activity, end of turn, speech to text, text to speech, barge-in, fillers, voice metrics | none | Pipecat, SmallWebRTC transport |

`core-backend` keeps no loan data of its own. The LMS and CRM stay the systems of record and are read over HTTP on every turn, so timeouts and retries are real.

## One chat turn

```mermaid
sequenceDiagram
  autonumber
  participant W as customer-web
  participant R as Runtime (core-backend)
  participant M as LLM
  participant T as Tool
  participant L as LMS (mock-enterprise)
  participant G as Grounding gate
  W->>R: POST /v1/agent/turns (SSE)
  R->>R: load conversation, workflow config, verified customer_id
  R->>M: system + history + allowed tools (stream)
  M-->>R: tool call get_loan_summary(loan_id)
  R-->>W: event tool_started
  R->>T: validate args, scope check, timeout
  T->>L: GET /lms/loans/{id}/schedule
  L-->>T: rows
  T-->>R: result (+ card)
  R-->>W: event card
  R->>M: tool result (stream continues)
  M-->>R: reply text, token by token
  R->>G: each complete sentence
  G-->>R: every ₹, % and date found in tool facts
  R-->>W: event text (sentence)
  R-->>W: event done (timings)
```

The model never supplies the customer: tools read `customer_id` from the verified conversation. A sentence whose figures are not in the turn's facts never reaches the customer; it is replaced with a safe line and counted.

## One voice turn

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant V as Voice service (private)
  participant R as Runtime (core-backend)
  B->>V: WebRTC audio
  V->>V: end of turn, speech to text
  V->>R: POST /v1/agent/turns channel=voice
  R-->>V: tool_started
  Note over V: tool still running at 700 ms: speak a filler line
  R-->>V: text (gated sentences)
  V->>B: speech for each sentence as it arrives
  R-->>B: card (via GET /v1/conversations/{id}/cards)
  B->>V: caller talks over the agent
  V->>R: POST /events {spoken_text}
  Note over R: only the spoken part is stored
```

Voice uses the same runtime, tools and gate as chat; only the channel style differs (shorter, spoken-friendly sentences). Long details such as a schedule are never read out: the agent says the key figures and the card lands in the chat panel of the same widget, or is emailed to the address on file when the caller asks.

## The reusable piece: Workflow Runtime

A workflow is a YAML file. The runtime reads it and supplies everything else.

```mermaid
flowchart LR
  LS["loan_servicing.yaml<br/>11 tools, 6 request categories"] --> RT
  CO["collections.yaml<br/>8 tools (2 new), 3 request categories"] --> RT
  subgraph RT["Workflow Runtime"]
    A["Agent loop, channel style"]
    B["Tool registry: schema, scope, timeout"]
    C["Action executor: idempotency, audit"]
    D["Grounding gate"]
    E["Cards"]
    F["Insights, per-workflow schema"]
  end
  RT --> AD["Shared adapters<br/>LMS, CRM, payments, email, LLM, telemetry"]
```

Collections, the second workflow, needed one config file and two new tools (`create_payment_link`, `record_promise_to_pay`). No runtime code changed. See [LLD.md](LLD.md) for the internals.

## Identity without login

```mermaid
stateDiagram-v2
  [*] --> Unverified
  Unverified --> AwaitingDetails: identifier given
  AwaitingDetails --> Verified: identifier + DOB match (in code)
  AwaitingDetails --> AwaitingDetails: mismatch, tries left
  AwaitingDetails --> Locked: 3rd mismatch
  Locked --> Unverified: after 30 minutes
  Verified --> Unverified: 15 minutes idle
```

Before verification the model is offered only `verify_identity`; customer tools are not in its tool list. The comparison runs in code against the LMS record, and the stored values never reach the model.

## Deployment view

| Environment | How it runs |
|---|---|
| Demo (reviewer machine) | `docker compose`: Postgres 16, Mailpit, core-backend, mock-enterprise, two static apps behind nginx. Voice service run separately by the presenter. |
| Local development | `make dev`: one virtualenv, local Postgres, two Uvicorn processes, two Vite dev servers |
| Production (proposed) | Stateless core-backend behind a load balancer, turn state in Redis, insights on a queue, voice service autoscaled in the same region. See [PRODUCTION.md](PRODUCTION.md). |

## Technology choices

| Choice | Why |
|---|---|
| Python 3.12 + FastAPI | Async streaming is first class (SSE, concurrent tool calls); the presenter changes it fastest in a live review |
| SQLAlchemy 2 + Postgres | One relational store for core, LMS and CRM schemas; SQLite in tests |
| React + Vite + TypeScript | Fast builds, typed clients for the APIs |
| Native LLM SDKs behind a thin adapter | Exact tool-call and stream events per provider ([ADR 0005](adr/0005-thin-llm-adapter.md)) |
| OpenTelemetry SDK writing to Postgres | Real spans and trace propagation now, a collector later ([ADR 0006](adr/0006-otel-to-postgres.md)) |
| Pipecat + SmallWebRTC (private) | Open-source voice pipeline with per-turn metrics; peer-to-peer WebRTC needs no media server |

## What is private, and why

The voice service is the presenter's own production code. Keeping all agent intelligence in `core-backend` means everything that answers, acts and is graded is in this repository; the private part only moves audio. The contract it implements is in [voice-agent-contract.md](voice-agent-contract.md).
