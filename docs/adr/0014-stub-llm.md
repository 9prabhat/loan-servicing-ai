# 0014 · Deterministic stub LLM for tests, evals and load

## Context
Tests must be deterministic and free; reviewers may not have API keys; load tests should measure our code, not a provider.

## Decision
A `stub` provider implements the same interface as the real adapters. It maps intents in the customer's message to tool calls, extracts identifiers, dates and names, and phrases answers from tool results with templates. `LLM_PROVIDER=stub` forces it; it is always available in admin.

## Alternatives considered
- **Mock the provider per test:** brittle and duplicated.
- **Real provider for every run:** slow, costly and non-deterministic.

## Consequences
- Every journey runs end to end without keys.
- The stub proves the runtime, tools, gate and cards, not the model's language understanding; the golden eval on a real provider covers that, run deliberately because it is billed.
