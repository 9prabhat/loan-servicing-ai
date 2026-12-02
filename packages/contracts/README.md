# Contracts

OpenAPI specs exported from the running services (`make contracts`). They are the source of truth for the
customer, voice-bridge and admin APIs (`core-backend`) and for the mock LMS, CRM and payment links
(`mock-enterprise`). The voice service contract is described in [docs/voice-agent-contract.md](../../docs/voice-agent-contract.md).

The web apps use small hand-written TypeScript types (`apps/*/src/api.ts`); generating them from these
specs (for example with `openapi-typescript`) is a production step.
