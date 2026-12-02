# Plan and status

The work ran in three parts: design, documents, then the build in fourteen steps that each ended with passing tests. Design decisions are not revisited during the build; they are recorded as [decision records](adr/README.md).

## Design (done)

- Refined requirements, journeys and quality targets.
- System design page: architecture, runtime, data model, APIs, security, production path.
- Screen designs for every customer and admin screen.
- Review walkthrough: architecture, latency and the path to production.

## Documents

- [x] README, docs index, requirements, plan
- [x] HLD, LLD, API, data model, voice contract
- [x] Latency, performance report template, observability
- [x] Security, testing, production
- [x] Demo script, change requests, interview Q&A
- [x] Decision records 0001–0014

## Build

Each step ended when its tests passed. Evidence: `make test` (11 mock-enterprise and 68 core-backend tests, both apps typecheck), `make eval` (10 golden journeys on chat and voice), `make load`, and browser runs of the demo path in Chrome. Results are in [performance-report.md](performance-report.md).

| Step | Scope | Done when | Status |
|---|---|---|---|
| B1 | **Finance:** EMI, schedule, position, foreclosure, statement, Indian formatting | `test_finance.py` passes: ₹25L at 8.75% for 240 months gives an EMI of ₹22,093; the schedule closes at zero; the RBI floating rule gives a zero charge; a fixed-rate quote adds 18% GST | done |
| B2 | **mock-enterprise:** LMS, CRM, payments, latency and fault middleware, bulk import | API tests pass: identity lookup, payment application, SR idempotency and dedupe | done |
| B3 | **Core platform:** config, database, models, clock, telemetry | Spans land in the database for a request; SQL spans are children of the request span | done |
| B4 | **Integrations:** LMS, CRM, payments clients; SMTP; LLM providers (Anthropic, Bedrock, OpenAI, Gemini, stub); catalogue | Retries and timeouts tested against a faulty mock; the catalogue shows only providers with keys | done |
| B5 | **Runtime and tools:** workflow configs, registry, executor, gate, cards, loop, identity, 11 + 8 tools | End-to-end turn with the stub passes journeys 1–10 in-process | done |
| B6 | **APIs and jobs:** customer, voice bridge, admin; insights and idle jobs | API tests pass; OpenAPI renders at `/docs` | done |
| B7 | **Seed:** 50 synthetic borrowers including the demo personas | `make seed` loads them; the personas answer journey 1 | done |
| B8 | **Tests:** scoping, identity lock, gate, runtime | No cross-customer read is possible in any test | done |
| B9 | **customer-web:** landing, chat, identity forms, cards, PDF, call button | Journeys 1–9 work in the browser | done |
| B10 | **admin-portal:** loans, requests, conversations, performance, trace, models | Each screen loads live data | done |
| B11 | **Eval and load:** golden journeys, eval runner, k6 and Python load runners | All journeys pass on the stub with zero gate refusals | done |
| B12 | **Packaging:** Dockerfiles, compose, Makefile, `.env.example` | `make dev` runs locally; compose file reviewed | done |
| B13 | **Private voice service** (separate repository) | A call completes a turn against the contract | built on a production voice-agent structure, kept private outside this repository: 256 ported and 21 new tests, including contract tests against the running backend; a live call needs `DEEPGRAM_API_KEY` |
| B14 | **Docs pass:** align documents with the code, fill the performance report | No document describes something the code does not do | done |

## Risks and how they are handled

| Risk | Effect | Mitigation |
|---|---|---|
| LLM first-token latency varies by provider and load | Voice p95 misses 1.8 s | Model chosen per channel in admin; prompt caching; parallel tool calls; filler line at 700 ms; measured per turn |
| The model states a figure that no tool returned | Wrong number told to a customer | Sentence-level grounding gate; failing sentences never reach the customer and are counted |
| Prompt injection asks for another customer's data | Data leak | Customer comes from the verified conversation, never from model arguments; tool set fixed by config |
| Date of birth guessed by brute force | Account takeover for reads | 3 tries then a 30-minute lock per identifier; generic replies; OTP step-up in production |
| Voice service unavailable on review day | No voice demo | Chat is complete without it; voice shown from the private repository on the presenter's machine |
| Paid LLM keys missing on a reviewer's machine | Demo cannot run | Deterministic stub provider runs every journey without keys |
| No Docker on the build machine | Compose file not exercised here | `make dev` path tested locally; compose kept minimal and standard |
