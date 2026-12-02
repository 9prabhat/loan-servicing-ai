# 0010 · Voice service private, behind a published contract

## Context
The voice pipeline is the presenter's own production code and cannot be shared in the submission.

## Decision
The voice service lives in a separate private repository. This repository publishes its contract (`docs/voice-agent-contract.md`): sessions, signed voice tokens, turns over the shared endpoint, events for barge-in and metrics, and failure behaviour. Without `VOICE_AGENT_URL`, the call button shows "Voice unavailable" and chat works fully.

## Alternatives considered
- **Include a simplified open voice agent:** a second voice implementation to maintain, and it would not be the one demonstrated.

## Consequences
- Reviewers see voice live in the session rather than running it themselves.
- All graded logic stays in this repository (ADR 0002).
