# 0005 · Thin LLMProvider adapter over native SDKs

## Context
Admin must pick provider and model per channel from whichever keys are set. The runtime needs exact streaming and tool-call events: `tool_started` drives voice fillers, and text deltas feed the gate.

## Decision
A small internal `LLMProvider` interface (`start` → `stream` → `add_tool_results`, plus `complete_json` for insights) with adapters for Anthropic (including Bedrock through the Anthropic SDK), OpenAI, Gemini and a deterministic stub. A curated catalogue lists tool-capable models per provider; a provider appears only when its credentials are in the server environment.

## Alternatives considered
- **LiteLLM or a similar gateway:** one interface for many providers, but it normalises away provider-specific tool-calling and streaming behaviour the runtime depends on, and adds a dependency on its release cadence (Thoughtworks Technology Radar notes similar concerns).

## Consequences
- Exact control of streaming, tool calls, prompt caching and refusal fallbacks per provider.
- Four small adapters to maintain.
