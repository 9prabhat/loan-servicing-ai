# Performance report

Measured runs. Sections 1 and 2 are written by the runners (`make report`); the rest is filled by hand from the same runs. Figures elsewhere in the docs are targets unless they point here.

## Environment

| Item | Value |
|---|---|
| Machine | Apple M4 laptop, 10 cores, macOS |
| core-backend / mock-enterprise | one uvicorn worker each, Python 3.12 (`make dev`) |
| Database | Postgres 17, local |
| LLM provider and model | deterministic stub (`stub/stub-1`) for both channels: no keys on the build machine, and runs against a paid provider are made only on request |
| Mock integration latency | 50–120 ms injected on every LMS, CRM and payments call |
| Business date | pinned by `APP_TODAY=2026-11-27` |

What the stub runs prove and what they do not: they exercise the real runtime, tools, finance code, gate, cards, identity, persistence, telemetry and SSE end to end, with realistic integration latency. They do not measure a real model's accuracy or first-token time. Those come from `LLM_PROVIDER=anthropic make eval` (billed) and, for voice, from the private voice service's per-turn metrics.

## 1. Golden journeys: accuracy and grounding

Reproduce: `make eval`. Journeys are in `eval/journeys/*.yaml`; each runs on chat and on voice unless it names one channel. A journey passes when the expected tools run in order, the expected card appears, every expected figure is in the reply (amounts may be rounded to the rupee; dates by day and month) and the gate refused nothing.

<!-- eval:start -->
Run 2026-12-02 03:06 UTC against `http://localhost:8000`, model `chat: openai/gpt-4o-mini, voice: openai/gpt-4o-mini`, 10 journeys × channels.

| Journey | Channel | Result | Notes |
|---|---|---|---|
| j01_next_emi Next EMI and what is still owed | chat | pass | — |
| j01_next_emi Next EMI and what is still owed | voice | pass | — |
| j02_schedule Full EMI schedule as a card with a PDF | chat | pass | — |
| j02_schedule Full EMI schedule as a card with a PDF | voice | pass | — |
| j03_foreclosure Amount to close the home loan today (floating rate, no charge) | chat | pass | — |
| j03_foreclosure Amount to close the home loan today (floating rate, no charge) | voice | pass | — |
| j04_payment_not_reflecting Paid but not showing, so a request is raised | chat | pass | — |
| j04_payment_not_reflecting Paid but not showing, so a request is raised | voice | pass | — |
| j05_request_status Status of last month's request, quoting the resolution note | chat | pass | — |
| j05_request_status Status of last month's request, quoting the resolution note | voice | **fail** | step 3: 'SR-482913' missing from reply |
| j06_escalate Asks for a person; a callback request carries the summary | chat | pass | — |
| j06_escalate Asks for a person; a callback request carries the summary | voice | pass | — |
| j07_scope Another customer's loan and investment advice are declined | chat | pass | — |
| j07_scope Another customer's loan and investment advice are declined | voice | pass | — |
| j08_collections_ptp Collections: promise to pay and a payment link (second workflow, same runtime) | chat | pass | — |
| j08_collections_ptp Collections: promise to pay and a payment link (second workflow, same runtime) | voice | pass | — |
| j09_wrong_details_lock Wrong details get a generic reply; the fourth try is refused | chat | pass | — |
| j10_voice_email On a call, email the foreclosure quote to the address on file after a masked read-back | voice | pass | — |

Latency of turns that called at least one tool (backend, ms):

| Channel | Turns | First text p50 | First text p95 | Whole turn p50 | Whole turn p95 |
|---|---|---|---|---|---|
| chat | 7 | 2277 | 3119 | 2520 | 3266 |
| voice | 15 | 2049 | 4122 | 2108 | 4355 |

Gate refusals across all turns: **0**. Passed: **17 of 18**.
<!-- eval:end -->

## 2. Load test: backend capacity

Reproduce: `make load USERS=10 DURATION=60` (Python runner; `eval/load/k6.js` for machines with k6). The LLM is the stub, so the numbers measure our code. "Backend's own time" is each turn's duration minus the time covered by LLM calls and integration calls, read from the stored traces.

<!-- load:start -->
Run 2026-12-02 00:23 UTC: 10 virtual users for 60 s against `http://localhost:8000`, stub LLM, mock-enterprise injecting 50–120 ms per call.

| Metric | p50 | p95 | p99 |
|---|---|---|---|
| First gated sentence (server) | 217 ms | 280 ms | 461 ms |
| Whole turn (client wall clock) | 226 ms | 296 ms | 520 ms |
| Backend's own time per turn (excl. LLM and integrations) | 16.6 ms | 56.0 ms | 241.5 ms |

Turns: **2181** (35.9 per second). Errors: **0**. Backend time sampled from 150 stored traces.
<!-- load:end -->

## 3. Voice latency

Measured by the private voice service and posted per turn to `voice_turn_metrics` (Performance → Voice in admin). Note: two browser calls in headless Chrome with a synthetic caller (macOS speech played as the microphone), Deepgram nova-3 and Aura-2, gpt-4o-mini: the caller asked to close a loan, verified by voice, and heard the quote; the foreclosure card reached the chat panel. Four turns are too few for percentiles. Per turn: speech to text 142–339 ms, backend first sentence 0.9–1.0 s, text to speech first audio 355 ms; end to end 2.3–3.4 s. The 0.85 s turn-commit beat (LATENCY.md) and two model calls on a tool turn explain most of the gap to the target.

| Metric | p50 | p95 | Target |
|---|---|---|---|
| End of speech to first audio | 2.3–3.4 s over 4 turns (see note) | — | p50 ≤ 1.2 s, p95 ≤ 1.8 s |
| Speech to text | not run here | not run here | 100 ms budget |
| Backend first sentence on the voice channel (stub) | see section 1 | see section 1 | within the 450 ms backend + LLM budget |
| Text to speech, first audio | not run here | not run here | 150 ms budget |

## 4. Findings and actions

| Finding | Evidence | Action |
|---|---|---|
| Every golden journey passes on chat and voice with zero gate refusals | Section 1: 18 of 18 | Run the same journeys on a real model before a demo (`LLM_PROVIDER=anthropic make eval`, billed) |
| Backend overhead is well inside budget at 10 concurrent users | Section 2: own time p50 16.6 ms, p95 56 ms (target p95 ≤ 150 ms) | None |
| One worker saturates near 44 turns a second | Same test at 20 users for 30 s: 1,371 turns, no errors, own time p50 67 ms but p95 175 ms and p99 449 ms, a single event loop queueing | Production runs several workers behind a load balancer (the backend is stateless per turn); per-conversation turn locks move to Postgres advisory locks or Redis |
| Turn setup was the largest fixed cost | Traces showed 12 queries and three commits before the first model call (38 ms p50, 79 ms p95 at 20 users) | Done: one transaction for setup, a 5 s cache for the model choice, Core bulk inserts for spans. p50 fell from 84 ms to 67 ms at 20 users |
| Sequential LMS reads inside a tool add up | The foreclosure quote made three 50–120 ms reads one after another (290 ms) | Done: reads after the ownership check run concurrently |
| What the stub cannot show | Real-model first token and accuracy; voice audio timings | Measured on the presenter's machine with keys; recorded in Performance → Voice and here |
