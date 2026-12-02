# Loan Servicing AI

An AI servicing desk for a retail lender's borrowers. Customers ask about their loans by chat or by voice in the browser. They get exact, customer-specific figures read from the loan system, can raise and track service requests, and see their EMI schedule and statement as cards in the chat. Ops staff manage loan data, work service requests, read conversation insights and watch latency in an admin portal.

The reusable platform piece is the **Workflow Runtime**: a workflow is a YAML config, and the runtime supplies the agent loop, tools, actions, a grounding gate and insights. It runs two workflows, **loan servicing** and **collections**.

> **Status:** built and tested. 79 automated tests pass, 10 golden journeys pass on chat and voice with zero gate refusals, and the load test is recorded in [docs/performance-report.md](docs/performance-report.md). Progress by step is in [docs/PLAN.md](docs/PLAN.md).

## Screenshots

**Voice call from the browser.** A separate call screen: state, live captions, and the documents the agent shares during the call.

![Voice call: call ended, with captions and the loan summary card on screen](docs/screenshots/01-voice-call.png)

**Chat.** Verified with the in-chat form; the foreclosure quote is computed in code and shown as a card with a PDF download.

![Chat: verified, foreclosure amount answered with a quote card](docs/screenshots/02-chat-foreclosure.png)

**Admin: customer.** Loans, conversations with outcomes, service requests and promises to pay. Contact details and the date of birth are masked; each reveal is audited.

![Admin portal: customer profile with loans and conversations](docs/screenshots/03-admin-customer.png)

**Admin: loan.** Schedule built by the same finance code the agent uses, the closure amount today, and payment recording.

![Admin portal: home loan with schedule and closure amount](docs/screenshots/04-admin-loan.png)

**Admin: trace of one turn.** Request, agent turn, two LLM calls, tools, each LMS call and every SQL statement, from OpenTelemetry spans.

![Admin portal: trace waterfall of one chat turn](docs/screenshots/05-admin-trace.png)

## What is in this repository, and what is not

| Part | Where | In this repo |
|---|---|---|
| core-backend: Workflow Runtime, tools, finance, identity, APIs, telemetry | `services/core-backend` | yes |
| mock-enterprise: mock LMS, CRM and payment links over HTTP | `services/mock-enterprise` | yes |
| customer-web: landing page, chat widget, call button | `apps/customer-web` | yes |
| admin-portal: loans, service requests, conversations, performance, model settings | `apps/admin-portal` | yes |
| Voice service: WebRTC audio, speech to text, text to speech, barge-in | private repository | **no** |

The voice service is private. It handles audio only and calls the same `POST /v1/agent/turns` endpoint that chat uses, so all agent logic is in this repository. Its interface is documented in [docs/voice-agent-contract.md](docs/voice-agent-contract.md). Without it, the call button shows "Voice unavailable" and chat works as usual.

## Quick start

```bash
cp .env.example .env        # add an LLM key (e.g. ANTHROPIC_API_KEY), or leave keys blank to run on the deterministic stub
make demo                   # docker compose: postgres, mailpit, services, apps, seed data

# customer-web   http://localhost:5173
# admin-portal   http://localhost:5174   (login from .env)
# core-backend   http://localhost:8000/docs
# mailpit        http://localhost:8025   (emails sent from voice calls)

make test                   # unit, scoping, identity, gate and runtime tests
make eval                   # golden journeys -> docs/performance-report.md
make load                   # load test against core-backend with the stub LLM
```

Without Docker (how it was built and measured):

```bash
make setup                  # .venv, Python deps, npm install for both apps, .env from the example
createdb loan_core && createdb loan_mock   # then point DATABASE_URL and MOCK_DATABASE_URL in .env at them
make dev                    # mock-enterprise :8100, core-backend :8000, web :5173, admin :5174, Mailpit :8025
make seed                   # 50 synthetic borrowers, including the demo personas Priya and Rahul
```

`make help` lists every target. The demo personas and the click path are in [docs/DEMO-SCRIPT.md](docs/DEMO-SCRIPT.md).

## Documents

Start with [docs/README.md](docs/README.md). The short path for a reviewer:

1. [Requirements](docs/REQUIREMENTS.md): what was built.
2. [High-level design](docs/HLD.md): the architecture in one read.
3. [Latency](docs/LATENCY.md) and [performance report](docs/performance-report.md): budgets and evidence.
4. [Path to production](docs/PRODUCTION.md).
5. [Decision records](docs/adr/README.md): why each choice was made.

Design artifacts (claude.ai pages shared separately): system design, screen designs, and the review walkthrough.

All customer data in this repository is synthetic.
