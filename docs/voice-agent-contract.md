# Voice service contract

The voice service is private and handles audio only. It turns the caller's speech into text, sends each final transcript to `core-backend` as a turn, and speaks the reply as it streams back. Everything that decides what to say, which tool to call and whether a figure is safe happens in `core-backend`, the same code that serves chat. Any implementation of this contract can replace the private one.

## Call setup

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser (customer-web)
  participant C as core-backend
  participant V as Voice service
  B->>C: GET /v1/voice/availability
  C-->>B: {available: true}
  B->>C: POST /v1/voice/sessions {conversation_id?}
  C-->>B: {conversation_id, voice_token, voice_url}
  B->>V: POST {voice_url}/api/offer (SDP offer, voice_token)
  V-->>B: SDP answer
  Note over B,V: WebRTC audio flows peer to peer
  V->>C: POST /v1/agent/turns {conversation_id, text: "", channel: "voice", event: "call_started"}
  C-->>V: greeting with AI and recording disclosure
```

`voice_token` is signed by `core-backend`, names one conversation, carries a `connect_by` time 5 minutes ahead, and expires after an hour. The voice service holds no signing secret: before accepting a WebRTC offer it calls `GET /v1/conversations/{id}` with the token and refuses the offer on a 401. Its `GET /health` returns 503 when its speech services are not configured, which keeps the call button in "Voice unavailable". The voice service sends it as `Authorization: Bearer` on every call back to `core-backend`. If the caller already passed the identity check in chat, the call continues verified; otherwise the agent verifies by voice.

## Per turn

| Step | Voice service does | Calls |
|---|---|---|
| 1 | Detects end of turn, runs speech to text | — |
| 2 | Sends the final transcript | `POST /v1/agent/turns {conversation_id, text, channel: "voice"}` (SSE) |
| 3 | On `tool_started`, starts a 700 ms timer; if no `text` has arrived when it fires, speaks one short hold line such as "Let me check that." | — |
| 4 | Speaks each `text` event as it arrives (text to speech per sentence), rewritten for the ear: `₹22,45,730.23` is said as rupees and paise in lakh grouping, `30 Nov` as "30 November", request numbers digit by digit. The transcript keeps the written text the grounding gate checked | — |
| 5 | Ignores `card` events; the browser receives cards from `GET /v1/conversations/{id}/cards` | — |
| 6 | After the turn, posts timings | `POST /v1/conversations/{id}/events` |

## Turn-taking

Only one turn is in flight. Finals that arrive while the caller is still speaking are merged; a final that arrives before any reply audio has played cancels that turn's stream and sends the merged text as one turn. A transcript too weak to act on gets a fixed "please say that again" line and never reaches `core-backend`. When the voice service closes a turn's stream early, `core-backend` still stores that turn (status `cancelled`) with whatever it had said.

## Barge-in

When the caller speaks over the agent, the voice service stops speech, cancels the SSE request, and reports exactly what was spoken. Listening sounds ("hmm", "okay", "haan") do not interrupt; the opening disclosure is protected for its first 2.5 seconds; a burst of interruptions within 10 seconds is treated as echo and suppressed briefly.

```json
POST /v1/conversations/{id}/events
{ "type": "interrupted", "turn_id": "t_9c1d", "spoken_text": "To close your home loan ending 7781 today, you'd pay" }
```

`core-backend` stores only `spoken_text` as the agent's message for that turn, so the next turn's history matches what the caller heard. The event may arrive before or after `core-backend` has stored the cancelled turn; it creates or updates the message by `turn_id`, so the order does not matter.

## Metrics event

```json
POST /v1/conversations/{id}/events
{ "type": "turn_metrics", "turn_id": "t_9c1d",
  "stt_ms": 96, "llm_ttfb_ms": 610, "tts_ttfb_ms": 142, "e2e_ms": 1180, "interrupted": false }
```

`e2e_ms` is measured from the end of the caller's speech to the first audio byte of the reply. These land in `voice_turn_metrics` and the Performance tab. Trace context travels in the W3C `traceparent` header on every call, so voice spans join the same trace as the backend turn.

## Ending

`POST /v1/conversations/{id}/end {reason: "caller_hung_up" | "agent_ended" | "error"}`. Before ending normally, the agent asks for a 1–5 rating; the insights job reads the answer from the transcript.

## Failure behaviour

| Situation | Behaviour |
|---|---|
| `VOICE_AGENT_URL` unset or unhealthy | `/v1/voice/availability` returns `false`; the call button reads "Voice unavailable"; chat is unaffected |
| `core-backend` turn fails | Voice service speaks "Sorry, I'm having trouble right now." and keeps the call open |
| Voice token expired before connect | `401`; the browser requests a new session |
| Network drop mid-turn | The turn is cancelled; on reconnect the browser starts a new voice session for the same conversation |

## What the voice service must not do

- Call an LLM, or decide what to say beyond fixed utility lines: the hold line, "please say that again", the silence check-in ("Are you still there?" after 8 s), the closing line (after 16 s of silence or at the call-duration cap), and the error line. None of them contains a figure.
- Store transcripts or audio; `core-backend` keeps the transcript, and recordings are out of scope for the POC.
- Send any identifier, date of birth or name anywhere other than `core-backend`.
