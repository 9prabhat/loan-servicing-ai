# 0004 · Mock core systems as a separate HTTP service

## Context
The POC must show actions across enterprise systems and realistic integration latency, without access to a real LMS or CRM.

## Decision
`mock-enterprise` is its own FastAPI service with LMS, CRM and payment-link APIs and its own schemas. It injects 50–120 ms of latency and a configurable failure rate. core-backend reaches it only through adapters with timeouts, retries on reads and idempotency keys on writes.

## Alternatives considered
- **Tables inside core-backend:** simpler, but integrations would be function calls with no timeouts, retries or latency, and swapping in a real system would mean untangling them.

## Consequences
- Integration behaviour (latency, failure, retries, idempotency) is real and measured.
- A real LMS or CRM replaces an adapter, with contract tests shared with the mock.
- One more container to run.
