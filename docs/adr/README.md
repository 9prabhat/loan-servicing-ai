# Decision records

Each record states the context, the decision, the alternatives that were considered and the consequences accepted. All are **accepted** as of 27 Nov 2026 unless marked otherwise.

| # | Decision | Chosen over |
|---|---|---|
| [0001](0001-typed-tools-not-rag.md) | Exact answers from typed tools and finance code | RAG over documents; text-to-SQL |
| [0002](0002-voice-brain-in-backend.md) | Voice agent logic runs in the shared backend | An LLM inside the voice service |
| [0003](0003-grounding-gate.md) | Sentence-level grounding gate on every figure | Prompt instructions alone |
| [0004](0004-mock-enterprise-over-http.md) | Mock core systems as a separate HTTP service | Tables inside core-backend |
| [0005](0005-thin-llm-adapter.md) | Thin LLMProvider adapter over native SDKs | LiteLLM or another gateway |
| [0006](0006-otel-to-postgres.md) | OpenTelemetry SDK writing spans to Postgres | Collector, Tempo and Prometheus in the POC |
| [0007](0007-no-login-identity.md) | No-login identity check: identifier + date of birth | OTP; an account login |
| [0008](0008-cards-in-chat-whatsapp-phase-2.md) | Details as cards in the chat; WhatsApp in phase 2 | WhatsApp delivery in phase 1 |
| [0009](0009-email-from-voice.md) | Email from voice calls, only to the email on file, unprotected PDF in phase 1 | Any address; password-protected PDF now |
| [0010](0010-private-voice-service.md) | Voice service private, behind a published contract | Voice code in the repository |
| [0011](0011-stack.md) | Python/FastAPI, React/Vite, Postgres | Node/Next.js |
| [0012](0012-schema-create-all.md) | Schema via `create_all` in the POC; Alembic in production | Migrations from day one |
| [0013](0013-history-as-text.md) | History replayed as text; append-only inside a turn | Replaying full provider transcripts |
| [0014](0014-stub-llm.md) | Deterministic stub LLM for tests, evals and load | Mocks per test; real provider for every run |
