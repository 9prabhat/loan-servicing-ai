# Latency

> Measured so far (stub LLM, local machine): backend's own time per turn p50 17 ms, p95 56 ms at 10 concurrent users; first gated sentence p95 280 ms including 50–120 ms injected per integration call. Details and the 20-user saturation point are in [performance-report.md](performance-report.md). Real-model and voice-audio figures need provider keys and are recorded there when run.

The voice target is 1.2 s at p50 and 1.8 s at p95, from the end of the caller's speech to the first audio of the reply. The largest slice, and the one most in our control, is the backend plus the LLM's first token. Chat is judged on time to the first sentence on screen. Every figure on this page is a **target** until [performance-report.md](performance-report.md) records a measured run.

## Voice budget, one turn without a tool call (p50 target)

| Stage | Owner | Budget | Cumulative |
|---|---|---|---|
| Turn end detected (silence after speech) | voice service | 300 ms | 300 ms Deepgram endpointing; see the note below on the commit beat |
| Speech to text, final transcript | voice service | 100 ms | 400 ms |
| Backend + LLM first token | shared backend | 450 ms | 850 ms |
| Grounding gate on the first sentence | shared backend | 100 ms | 950 ms |
| Text to speech, first audio | voice service | 150 ms | 1,100 ms |
| Network and jitter buffer | network | 100 ms | **1,200 ms** |

A tool call adds its own time (LMS reads are 50–120 ms in the mock, plus a second LLM round trip). Past 700 ms with no text, the voice service speaks a filler line so the caller is never left in silence.

## Chat and backend targets

| Measure | Target |
|---|---|
| Chat time to first sentence, one tool call | p95 ≤ 1.5 s |
| Backend time excluding LLM and integrations | p95 ≤ 150 ms |
| Voice, end of speech to first audio | p50 ≤ 1.2 s, p95 ≤ 1.8 s |
| Tool still running | filler line after 700 ms |
| Integration read (LMS, CRM) | p95 ≤ 250 ms including the injected delay |

## Where the time goes, and the levers

| Cost | Lever in this design |
|---|---|
| **LLM first token** is the biggest and most variable slice | Voice and chat each pick a model in admin; the fastest tool-capable model goes on voice. The system prompt and tool schemas are prompt-cached; history is sent as compact text; effort is set low for conversational turns. |
| **A second tool call** costs another LLM round trip | The model may call independent tools in one step and they run concurrently. The customer's loan list is loaded at verification, so the common first question needs no extra call. |
| **The gate** could hold every sentence | It holds only until a sentence is complete; later sentences are checked while earlier ones are being spoken. |
| **Speech** waiting for the whole reply | Text streams sentence by sentence into text to speech. |
| **Extra hop** from voice service to core-backend | Both run in one region; the hop is its own span, measured, not assumed. |
| **Integration calls** | Pooled keep-alive HTTP connections, 2 s timeouts, retries on reads only. |
| **Database** on the turn path | One read for the conversation, batched writes after the reply; spans are written in the background, off the turn path. |

## How each number is measured

| Number | Source |
|---|---|
| Turn, LLM call, tool, HTTP and SQL durations | OpenTelemetry spans written to the `spans` table; one trace per turn |
| Time to first sentence (chat) | `done.first_text_ms` on the SSE stream, also a span attribute |
| Voice stages (STT, LLM TTFB, TTS TTFB, end to end) | Pipecat per-turn metrics, posted by the voice service to `/events` |
| Route latency | Server spans from the HTTP middleware, grouped by route template |
| Percentiles | `GET /v1/admin/metrics/latency`, shown on the Performance tab |
| Evidence | `eval/run.py` (golden journeys, accuracy and latency) and the load test with the stub LLM, recorded in the performance report |

The trace for any turn opens as a waterfall in admin: turn → LLM calls → tools → HTTP and SQL.

## Known risks

- **Provider variance dominates p95.** A slow provider moves voice p95 past 1.8 s regardless of our code. Mitigation: switch the voice model in admin without a restart; production adds failover to a second provider.
- **Two sequential tools** (for example, payments then a service request) add an LLM round trip. Mitigation: allow parallel calls; prefetch at verification.
- **Cold prompt cache** after a deploy or model switch makes the first turns slower. Mitigation: a warm-up request at start-up.
- **Mock latency is not real latency.** Real LMS reads may be slower; the adapter timeouts and the filler line are designed for that, and production measures it per integration.

## Turn end: speed against talk-over

The voice service uses a turn manager proven in production, which commits a turn 0.85 s after the recogniser marks the speaker finished. That value came from replaying recorded calls: at 0.25 s a large share of replies answered a caller mid-sentence, and 0.85 s sits at the knee of the curve, in line with LiveKit's 0.5–3 s. That beat sits on top of the 300 ms endpointing, so a reply that is ready instantly still starts about 1.1 s after the caller stops, and the 1.2 s p50 target above is not reachable with it.

It is one setting (`FLUSH_MS` in the voice service). Lower values trade talk-over for speed; the optional smart-turn model (`TURN_MODEL=smart_turn_v3`) lets a longer beat cut fewer callers off. The choice is recorded in the performance report once measured on calls.

