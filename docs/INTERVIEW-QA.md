# Questions reviewers usually ask

Short answers, each pointing to where the detail lives. Grouped by topic.

## Architecture

**1. Walk us through the architecture in one minute.**
Five services. customer-web and admin-portal are React apps. core-backend runs the Workflow Runtime for chat and voice, plus identity, finance, cards, insights and telemetry. mock-enterprise is the LMS, CRM and payment links over HTTP. A private voice service turns audio into text and back and calls the same turn endpoint chat uses. See [HLD.md](HLD.md).

**2. Why is the agent logic in the backend and not in the voice service?**
One brain for both channels: the same tools, gate and scoping apply to chat and voice, and everything that answers or acts sits in reviewed code. The cost is one in-region hop per voice turn, which is measured. [ADR 0002](adr/0002-voice-brain-in-backend.md).

**3. What exactly is the reusable piece?**
The Workflow Runtime. A workflow is YAML: persona, channel styles, tools, verification policy, request categories, insights fields. The runtime supplies the loop, tool registry, action executor (idempotency, audit), grounding gate, cards and insights. Collections reused it with one YAML and two new tools.

**4. Why a separate mock-enterprise service instead of tables in the backend?**
So integrations behave like integrations: real HTTP, timeouts, retries, idempotency keys, injected latency and failures. Swapping in a real LMS means replacing an adapter, not untangling tables. [ADR 0004](adr/0004-mock-enterprise-over-http.md).

**5. How does a conversation stay consistent across chat and voice?**
It is one conversation record. A voice session continues the same conversation id; if the caller verified in chat, the call starts verified. Cards from voice turns reach the chat panel through the cards stream.

**6. What would you change first if you had another week?**
Context memory (FR7), real-provider evals in CI, WhatsApp, and replacing `create_all` with migrations.

## Accuracy: why not RAG

**7. Why not an LLM connected to a vector database?**
A question about a customer's loan has one right answer, in the LMS. Retrieval finds similar text; it does not compute a foreclosure amount as of today. Typed tools read the record and finance code does the arithmetic. [ADR 0001](adr/0001-typed-tools-not-rag.md).

**8. Why not text-to-SQL?**
Invalid or unsafe queries, unpredictable latency, and no ownership check. Typed tools are vetted, parameterised and scoped to the verified customer.

**9. How do you stop the model inventing a number?**
The grounding gate. Each sentence is held until every amount, rate and date in it is found in this conversation's tool outputs. A failing sentence never reaches the customer; it is replaced and counted. [ADR 0003](adr/0003-grounding-gate.md).

**10. What does the model still do?**
Understands the question, picks the tool and its arguments, and phrases the answer. It never does arithmetic and never chooses the customer.

**11. How are policies like foreclosure charges handled?**
A per-product policy table in code (`finance/policy.py`), including the RBI 2025 rule: no foreclosure charge on floating-rate loans to individuals for non-business use. The quote returns the reason, so the agent can explain it.

## Latency

**12. What is your voice latency budget?**
1.2 s p50 from end of speech to first audio: turn end 300, STT 100, backend + LLM first token 450, gate 100, TTS 150, network 100. p95 target 1.8 s. [LATENCY.md](LATENCY.md).

**13. Where does most of the time go?**
The LLM's first token, and a second LLM round trip when a tool is called. Those are the levers: model per channel, prompt caching, parallel tool calls, prefetch at verification.

**14. Doesn't the gate add latency?**
Only on the first sentence (budgeted at 100 ms). Later sentences are checked while earlier ones are spoken.

**15. What happens when a tool is slow?**
At 700 ms with no text, the voice service speaks a filler line. Tools time out at 2 s; reads retry; the customer gets an honest apology and a request offer if it still fails.

**16. How did you measure it?**
OpenTelemetry spans for every turn, LLM call, tool, HTTP and SQL call; Pipecat per-turn voice metrics; the golden eval and a load test with a stub LLM. Results are in [performance-report.md](performance-report.md).

## Voice

**17. Why Pipecat and SmallWebRTC?**
An open-source pipeline with per-turn metrics (STT, LLM and TTS time to first byte) and peer-to-peer WebRTC that needs no media server for a browser demo.

**18. How does barge-in work?**
The voice service stops speech, cancels the turn stream and reports the text actually spoken. The backend stores only that, so history matches what the caller heard.

**19. How do you verify someone on voice?**
The same check, one detail per reply: first the loan number, mobile or email, then the date of birth. The agent reads a loan number back if unsure, never repeats the date of birth, and the caller can tap the details into the on-screen form instead.

**20. Why not read the schedule out on a call?**
Nobody can follow 184 rows by ear. The agent says the key figures; the table lands in the chat panel, or is emailed to the address on file after a masked read-back.

**21. Why is the voice code private?**
It is the presenter's own production code. The contract is public, and any implementation of it works.

## Identity and security

**22. Why no OTP?**
The brief was no login or account. An identifier plus date of birth is weaker than OTP because others may know a date of birth; it is offset by a 3-try lock, replies that reveal nothing, documents only to contacts on file, and an OTP step-up for risky actions in production. [ADR 0007](adr/0007-no-login-identity.md).

**23. Can someone enumerate customers?**
No: an unknown identifier and wrong details get the same reply, and the lock applies per identifier.

**24. What stops prompt injection from reading another customer's loan?**
Tools take the customer from the verified conversation, not from model arguments, and the LMS client checks ownership. A loan the customer does not own returns "not found".

**25. Does the model ever see the date of birth?**
It sees what the customer typed in that one turn, to extract it. The stored values never reach it, and the message is stored redacted, so later turns never contain it.

**26. What about PII in logs?**
Mobile and account numbers are masked to the last 4 digits; the date of birth is never logged; SQL parameter values are not recorded.

## Scale and reliability

**27. How does this scale to a large lender's traffic?**
core-backend is stateless per turn: conversation state is in Postgres (Redis in production), so it scales horizontally. Insights run on a queue. The voice service scales on active calls. The bottleneck is LLM throughput, handled with provider quotas and a second provider.

**28. What if the LLM provider goes down?**
Turns fail fast with an apology. Admin switches provider for the next turn without a restart; production adds automatic failover.

**29. What if the LMS is slow or down?**
Timeouts, retries on reads, a circuit breaker in production, and an honest message with a request offer.

**30. How do you avoid duplicate actions on retries?**
Every action carries an idempotency key built from conversation, tool and arguments; the CRM also merges into an open request on the same loan and category.

**31. Why Postgres for spans?**
It gives real traces and percentiles with no extra infrastructure in a POC. Production swaps the exporter for an OTLP collector. [ADR 0006](adr/0006-otel-to-postgres.md).

## LLM choice and cost

**32. Which model do you use, and why?**
OpenAI gpt-4o-mini for every chat and voice turn, the same choice as in a production voice platform I run: fast, cheap, good at tool calls, and the grounding gate catches any figure it invents. Reasoning work with nobody waiting (insights over a finished conversation) runs on DeepSeek. The admin can only pick providers whose key is on the server.

**33. Why not LiteLLM?**
Voice fillers and the gate need exact tool-call and streaming events, which gateways flatten. Three thin adapters are less risk. [ADR 0005](adr/0005-thin-llm-adapter.md).

**34. What does a conversation cost?**
Chat cost is turns × tokens × price, less prompt-cache savings; voice adds speech minutes. Token counts per turn come from the eval's LLM spans; the formula and measured figures are in [PRODUCTION.md](PRODUCTION.md#cost-per-conversation).

**35. How do you change models safely?**
Run the golden eval on the new model first; switch in admin; every conversation records the model it used, so the Performance tab compares them.

## Quality and evals

**36. How do you know it is correct?**
Finance unit tests against hand-checked numbers; scope, identity and gate tests; end-to-end runtime tests with a deterministic stub LLM; golden journeys on a real model that check tools, figures and zero gate refusals. [TESTING.md](TESTING.md).

**37. Why a stub LLM?**
Deterministic tests that run without keys or cost, and load tests that measure our code rather than the provider. [ADR 0014](adr/0014-stub-llm.md).

**38. How would you keep quality up after launch?**
Goldens in CI for every prompt, model or config change; shadow mode for new workflows; sampled human review; alerts on gate refusals.

## Forward deployment and team

**39. How would you take this to a lender?**
Gated rollout: shadow mode, read-only pilot, actions, scale, each gate a number agreed up front. [PRODUCTION.md](PRODUCTION.md).

**40. What do you need from the lender in week one?**
Top call reasons from contact-centre data, API access to the LMS and CRM (the usual critical path), a risk and compliance contact, and agreed success metrics.

**41. How would you staff it?**
A small forward-deployed pod, working alongside the lender's integration owner, risk and compliance lead, and contact-centre lead. Weekly review against the gate metrics.

**42. How does this become a platform rather than a one-off?**
Each new lender is configs, adapters and a policy table. Tools and the runtime stay shared, so improvements reach every customer.

## Looking back

**43. What trade-off are you least comfortable with?**
Knowledge-based verification for read access. It meets the brief, but production needs the OTP step-up and risk signals.

**44. What did you deliberately leave out?**
PSTN, Hindi voice, WhatsApp, password-protected PDFs, multi-tenancy, migrations, DPDP consent flows. Each is in phase 2 or the production plan.

**45. What surprised you?**
How much of the work is outside the model: identity, money arithmetic, idempotency, timeouts and observability decide whether the answers can be trusted.
