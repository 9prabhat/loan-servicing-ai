# Path to production

Production keeps the runtime and changes what surrounds it: real adapters, stronger identity for actions, more channels, and operations a bank's risk team will sign off. I would roll it out with one lender in gated phases, read-only journeys first.

## Rollout

```mermaid
flowchart LR
  P0["0 · Shadow mode<br/>weeks 1–6<br/>real LMS and CRM adapters<br/>staff check each reply<br/>real questions become goldens"]
  GA{"Gate A<br/>goldens 100% grounded<br/>0 cross-customer reads"}
  P1["1 · Read-only pilot<br/>weeks 7–10<br/>5% of web traffic<br/>EMI, dues, request status<br/>human handoff on request"]
  GB{"Gate B<br/>CSAT at or above the human desk<br/>voice p95 ≤ 1.8 s"}
  P2["2 · Actions<br/>weeks 11–16<br/>requests, payment links<br/>OTP step-up<br/>WhatsApp, Hindi voice"]
  GC{"Gate C<br/>no duplicate actions<br/>risk team sign-off"}
  P3["3 · Scale<br/>week 17 onward<br/>all traffic, phone calls<br/>second lender by config<br/>SLOs and on-call"]
  P0 --> GA --> P1 --> GB --> P2 --> GC --> P3
```

Weeks are indicative. Each gate is a number agreed with the lender before its phase starts, so moving on is a check, not a debate.

## What changes, by area

| Area | In this POC | In production |
|---|---|---|
| Core systems | Mock LMS and CRM over HTTP | Real adapters behind the same interfaces; contract tests shared with the mocks; circuit breakers; reads through an API gateway or a read replica |
| Identity | Identifier and date of birth, 3-try lock | The same for reads; OTP to the registered mobile before actions and contact changes; risk signals (device, velocity) |
| Channels | Web chat, browser voice, email from calls | Phone calls over SIP, Hindi and Hinglish voice, WhatsApp, password-protected PDFs |
| LLM | Provider and model picked in admin | In-region endpoint, failover to a second provider, an eval run before any model switch |
| Scale | One instance of each service | Stateless core-backend behind a load balancer, turn state in Redis, insights and sends on a queue with dead-lettering, voice service autoscaled on active calls in the same region |
| Data | `create_all` schema, one Postgres | Alembic migrations, managed Postgres with replicas, per-lender databases or row-level tenancy |
| Observability | OpenTelemetry into Postgres, admin tab | OTLP collector into tracing and metrics stores, dashboards, alerts on voice p95, tool errors and gate refusals |
| Quality | Golden eval and load test | Goldens in CI for every prompt, model or config change; shadow mode for new workflows; sampled human review |
| Compliance | Synthetic data | DPDP Act consent and retention, data kept in India, RBI outsourcing audit trail, AI and recording disclosure, collections contact hours |

## Service levels proposed

| SLO | Target |
|---|---|
| Availability of chat | 99.9% monthly |
| Voice end to end | p95 ≤ 1.8 s |
| Chat first sentence | p95 ≤ 1.5 s |
| Figures correct (audited sample) | 100% |
| Duplicate actions | 0 |

## Scaling the platform across lenders

Each new lender gets workflow configs, adapters for its systems, and its policy table, not a fork of the runtime. Tool code stays shared; per-lender differences live in configuration and adapters. This is how one forward-deployed team serves many BFSI customers.

## Cost per conversation

Cost is dominated by LLM tokens on chat and by speech services on voice.

```
chat cost  = turns × (input tokens × input price + output tokens × output price)
             − cache savings on the system prompt and tool schemas
voice cost = chat cost + minutes × (speech-to-text price + text-to-speech price) + media
```

Token counts per turn come from the `llm.call` spans (input, output and cache-read tokens) recorded by the eval. The measured figures go in [performance-report.md](performance-report.md); prices come from the chosen providers' current price lists at the time of the estimate.

## How I would run it with a lender

1. **Week one:** pull the top call reasons from the lender's contact-centre data, and pick the journeys that cover most of the volume.
2. **Agree success metrics up front:** containment without a human, figures correct on an audited sample, CSAT against the human desk, voice p95.
3. **Map each tool** to its source system, access path, owner and SLA. Integration access is usually the critical path, so it starts on day one.
4. **Run a small forward-deployed pod** alongside the lender's integration owner, risk and compliance, and contact-centre lead. Review weekly against the gate metrics.
5. **Keep the platform common:** each new lender gets configs and adapters, never a fork.
