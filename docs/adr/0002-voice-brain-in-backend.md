# 0002 · Voice agent logic runs in the shared backend

## Context
Voice and chat must give the same answers with the same safety rules. The voice code is the presenter's private IP and cannot be shared.

## Decision
core-backend runs the agent loop for both channels and streams text over `POST /v1/agent/turns`. The private voice service handles audio only: turn detection, speech to text, text to speech, barge-in, fillers and voice metrics.

## Alternatives considered
- **LLM inside the voice service** (the common Pipecat pattern): one fewer hop, but two copies of tools, gate and scoping, and the graded intelligence would be private.

## Consequences
- One brain, one set of tests, one gate for both channels; the graded logic is in the repository.
- One extra in-region hop per voice turn, measured as its own span.
- The voice service needs only the contract in `docs/voice-agent-contract.md`.
