# 0011 · Python/FastAPI, React/Vite, Postgres

## Context
The review includes a live change request, so the stack must be one the presenter changes fastest, and it must stream well.

## Decision
Python 3.12 with FastAPI and SQLAlchemy 2 for both services; React with Vite and TypeScript for both apps; Postgres for storage (SQLite in tests).

## Alternatives considered
- **Node / Next.js:** equally capable, but slower for the presenter to change live; Python has the strongest LLM and voice (Pipecat) ecosystem.

## Consequences
- Async streaming (SSE, concurrent tool calls) is first class.
- Two languages in the repository (Python and TypeScript), with types generated from OpenAPI to keep the apps in step.
