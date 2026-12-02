# 0013 · History replayed as text; append-only inside a turn

## Context
Each turn sends the conversation so far to the model. Providers' newer models sign thinking blocks and reject requests whose earlier content was edited; tool results from earlier turns also inflate tokens and latency.

## Decision
Earlier turns are replayed as plain user and assistant text only, without thinking or tool blocks. Inside one turn's tool loop, the provider conversation is append-only: assistant content is passed back unchanged with the tool results. When identity is verified mid-turn, a fresh provider turn starts with the new tool set instead of editing the current one. Figures from earlier turns stay usable because the gate's facts include all tool outputs in the conversation.

## Alternatives considered
- **Replay full provider transcripts:** maximum context, but larger requests, provider-specific formats in storage, and risk of rejected edits.

## Consequences
- Smaller, provider-neutral history; stable prompt-cache prefix for system and tools.
- The model does not see raw tool payloads from earlier turns; it calls the tool again when it needs details.
