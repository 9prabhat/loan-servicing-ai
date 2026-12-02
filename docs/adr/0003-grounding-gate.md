# 0003 · Sentence-level grounding gate

## Context
A wrong figure told to a borrower is the costliest failure. Prompt instructions reduce but do not eliminate invented or altered numbers, and prompt injection can push the model to state a figure.

## Decision
The runtime buffers the reply into sentences and holds each one until every amount, percentage and date in it is found in the conversation's facts: tool outputs, figures the customer stated, and today's date. Amounts may match after rounding to the rupee. A failing sentence and the rest of that reply are replaced with a safe line and counted.

## Alternatives considered
- **Prompt instructions alone:** no enforcement.
- **Regenerate on failure:** better wording, but adds a full LLM round trip in the worst case; kept as a production option.
- **Check the whole reply before sending:** safe but delays first audio by the full reply time.

## Consequences
- No unsupported figure reaches a customer; refusals are a monitored metric.
- Adds latency only to the first sentence (100 ms budget).
- Figures must be phrased in recognisable forms (₹, %, day-month dates); the prompt asks for that.
