# Change requests: where each lands

The design keeps likely changes small and local. A new capability is usually one tool file plus one line of YAML; a new workflow is one YAML file. The runtime itself rarely changes. Estimates assume the presenter is making the change live with tests.

| Likely ask | Where it lands | Steps | Estimate |
|---|---|---|---|
| **"Add a new question the agent can answer"** (e.g. "what charges are on my loan?") | `tools/loans.py`, `workflows/loan_servicing.yaml` | Add a `@tool get_charges(loan_id)` reading `/lms/loans/{id}/charges`; list it in the YAML; add a stub intent and a golden journey | 15–20 min |
| **"Add a new action"** (e.g. request an NOC after closure) | `tools/service_requests.py` or a new tool file, YAML | Add the category to `sr_categories`, or a new action tool with an idempotency key; the executor handles audit and retries | 15–20 min |
| **"Add a new workflow"** (e.g. KYC renewal reminder, insurance renewal) | `workflows/<name>.yaml`, maybe one tool | Copy a YAML, set persona, tools, request categories and insights fields; register it; open it from the landing page | 20–30 min |
| **"Change a policy or charge"** (e.g. 3% foreclosure on fixed-rate personal loans) | `finance/policy.py`, `tests/test_finance.py` | Change the table value; update the test; the quote and the reason text follow | 5–10 min |
| **"Add a new request category with its own SLA"** | `mock_enterprise/crm/service.py`, YAML | Add the category and SLA hours; list it in `sr_categories` | 5–10 min |
| **"Verify with something else too"** (e.g. last 4 of PAN) | `identity/service.py`, `customers` model, YAML `confirm` list, verify form | Add the field to the LMS record and the comparison; add it to the form and the tool schema | 25–35 min |
| **"Show a new card"** (e.g. a payment receipt) | `runtime/cards.py`, `documents/pdf.py`, widget card renderer | Add a card kind built from tool rows; render it in the widget; optional PDF | 20–30 min |
| **"Switch or add an LLM provider"** | `integrations/llm/<provider>.py`, `catalog.py` | Implement `start()` and `stream()` for the SDK; add its models to the catalogue; it appears in admin when its key is set | 30–45 min |
| **"Change how the agent speaks on voice"** (shorter replies, a different filler) | YAML `channels.voice`, `runtime/prompts.py` | Edit the channel style or filler threshold; no redeploy of the voice service | 5 min |
| **"Answer in Hindi"** | prompts, voice service STT and TTS settings | Add a language instruction per conversation; voice needs Hindi STT and TTS models (private service config) | 15 min chat, voice depends on provider |
| **"Send the schedule on WhatsApp"** | phase 2: `integrations/whatsapp.py`, a new tool | Cloud API document message or utility template; mock outbox when keys are absent; documents only to the mobile on file | 45–60 min |
| **"Add a guardrail"** (e.g. never discuss a settlement amount) | system prompt rules in YAML + a gate rule | Add the rule; add a golden journey that must decline | 10–15 min |
| **"Show a new metric on Performance"** | span attribute in the runtime, `api/admin/metrics.py`, a chart | Emit the attribute; group by it in the metrics query; add a tile | 20–30 min |

## How a change is checked live

1. `make test` for the unit and safety tests.
2. Add or edit the golden journey that covers the change; `make eval` for that journey only (`python eval/run.py --only j11`).
3. Show it in the browser and in the admin conversation view.
