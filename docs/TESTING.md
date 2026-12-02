# Testing

Correctness is tested at four levels: the finance code against hand-checked numbers, the runtime's safety rules (scope, identity, gate), whole conversations end to end with a deterministic LLM, and golden journeys that measure accuracy and latency on a real or stub model.

## Levels

| Level | What it proves | How | Runs |
|---|---|---|---|
| **Finance unit tests** | EMI, schedule, foreclosure and statement are exact | `pytest services/core-backend/tests/test_finance.py`; e.g. ₹25,00,000 at 8.75% for 240 months gives an EMI of ₹22,093; the schedule closes at exactly ₹0.00; a floating-rate personal-use loan has no foreclosure charge; a fixed-rate loan adds 18% GST on the charge | every change |
| **Scope tests** | No cross-customer access is possible | Verified as customer A, ask for customer B's loan by id, by prompt injection and by direct tool call: always "not found" | every change |
| **Identity tests** | Generic replies and the lock | Wrong DOB, wrong name, unknown identifier all produce the same reply; the 4th try in 30 minutes is refused; honorifics and case are normalised | every change |
| **Gate tests** | Unsupported figures never reach the customer | Sentences with matching, rounded, missing and altered figures; decimals and abbreviations do not split sentences | every change |
| **Runtime end-to-end** | Journeys work through the real loop, executor, cards and SSE | Stub LLM + mock-enterprise in-process (HTTPX ASGI transport); assert events, tool calls, cards and stored messages | every change |
| **mock-enterprise API tests** | The mock behaves like a system of record | Payment application, SR idempotency and dedupe, injected faults | every change |
| **Golden journeys** | Accuracy, grounding and latency on a whole model | `eval/run.py` runs journeys 1–10 from `eval/journeys/*.yaml` on chat and voice; checks expected tools, required figures and zero gate refusals; writes a latency table | before a demo, after any prompt, model or config change |
| **Load test** | Backend capacity without provider noise | k6 or the Python runner against core-backend with `LLM_PROVIDER=stub` | before a demo |
| **Manual demo checklist** | The screens work | [DEMO-SCRIPT.md](DEMO-SCRIPT.md) | before a demo |

## The stub LLM

Tests and the default eval use a deterministic stub provider ([ADR 0014](adr/0014-stub-llm.md)). It maps intents to tool calls and phrases answers from tool results with templates, so the runtime, tools, gate and cards are tested without network or cost. The same journeys run against a real provider with one environment variable; real-provider runs are billed and run deliberately.

## A golden journey file

```yaml
# eval/journeys/j03_foreclosure.yaml
id: j03_foreclosure
title: Amount to close the home loan today (floating rate, no charge)
workflow: loan_servicing
persona: priya                     # chat: the in-chat form; voice: details spoken in a turn
steps:
  - say: "How much do I need to close my home loan today?"
  - verify: true
    expect_tools: [quote_foreclosure]
    expect_card: foreclosure
    expect_figures: ["₹22,45,730.23", "30 Nov 2026"]
    expect_text: ["foreclosure charge"]
```

Every step also fails on any gate refusal or turn error. Figures match when equal or equal after rounding to the rupee; dates by day and month, so the same journeys can grade a real model's wording.

## What the suites contain

| File | Tests | Covers |
|---|---|---|
| `services/core-backend/tests/test_finance.py` | 23 | EMI, schedule, position, foreclosure (RBI floating rule, fixed-rate charge with GST), statement, Indian formatting |
| `tests/test_gate.py` | 7 | Matching, rounded and altered figures; dates; sentence splitting with decimals and abbreviations |
| `tests/test_runtime.py` | 10 | Journeys 1–10 through the HTTP API, the real loop and mock-enterprise in-process |
| `tests/test_safety.py` | 14 | Tools hidden before verification, forged cross-customer calls, an invented figure replaced, schema rejection of extra arguments, upstream faults, read retries, token scope, provider catalogue, identifier and name normalising, idle expiry, trace spans |
| `tests/test_admin.py` | 7 | Login, add loan then answer in chat, CSV import errors, payments, request workflow and audit, conversation detail with insights and metrics, model settings |
| `tests/test_cancelled_turns.py` | 2 | A voice turn cut off mid-reply is still stored, and the barge-in event sets what was heard in either order |
| `tests/test_telemetry.py` | 1 | Request and SQL spans written with parentage; incoming traceparent honoured |
| `tests/test_anthropic_adapter.py` | 1 | The Anthropic adapter against the real SDK over a mock transport: fallback beta, effort, caching, eager input streaming, append-only tool loop |
| `services/mock-enterprise/tests/` | 11 | Identity lookup, derived instalment status, payment application, request idempotency and merge, lifecycle, payment links and the pay page, promises, injected faults |

## What is not tested automatically

- Real voice audio: the voice service is private; voice latency is measured on the presenter's machine and recorded in the performance report.
- The Docker Compose file on this build machine (Docker is not installed); it is exercised on the presenter's machine before the review.
- The browser path is checked by driving Chrome headless through the demo steps (landing, form verification with wrong then correct details, cards, PDF download, scope refusal, every admin screen); those scripts are not part of `make test`.
