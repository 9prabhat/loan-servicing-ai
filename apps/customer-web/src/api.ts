// Thin client for core-backend's customer API. Turns stream back as server-sent events.

export const API = (import.meta.env.VITE_API_URL as string | undefined) ?? "";

export type Workflow = "loan_servicing" | "collections";

export interface Card {
  card_id: string;
  kind: string;
  title: string;
  subtitle?: string | null;
  rows: [string, string][];
  table?: { columns: string[]; rows: (string | number)[][] } | null;
  actions: { kind: string; label: string; url: string }[];
  note?: string | null;
  pdf?: boolean;
  pdf_url?: string;
  loan_id?: string | null;
  identify_by?: string[];
  tries_left?: number | null;
}

export interface Session {
  conversation_id: string;
  token: string;
  greeting: string;
  workflow: Workflow;
}

export type TurnEvent =
  | { event: "turn"; data: { turn_id: string; trace_id: string } }
  | { event: "tool_started"; data: { call_id: string; tool: string } }
  | { event: "tool_finished"; data: { call_id: string; tool: string; status: string; ms: number } }
  | { event: "card"; data: Card }
  | { event: "verified"; data: { first_name: string } }
  | { event: "text"; data: { text: string } }
  | { event: "notice"; data: { kind: string; tool?: string } }
  | { event: "done"; data: { turn_id: string; first_text_ms: number | null; total_ms: number; model: string } }
  | { event: "error"; data: { code: string; message: string } };

async function json<T>(r: Response): Promise<T> {
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
  return body as T;
}

export async function startConversation(workflow: Workflow, channel: "chat" | "voice" = "chat"): Promise<Session> {
  const r = await fetch(`${API}/v1/conversations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workflow, channel }),
  });
  return json<Session>(r);
}

export type VerifyResult =
  | { status: "matched"; first_name: string }
  | { status: "not_matched"; tries_left: number }
  | { status: "locked"; retry_after_minutes: number };

export async function verify(s: Session, body: { identifier: string; date_of_birth: string }) {
  const r = await fetch(`${API}/v1/conversations/${s.conversation_id}/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
    body: JSON.stringify(body),
  });
  return json<VerifyResult>(r);
}

/** POST a turn and call onEvent for each SSE event as it arrives. */
export async function sendTurn(s: Session, text: string, onEvent: (e: TurnEvent) => void, event?: "verified") {
  const r = await fetch(`${API}/v1/agent/turns`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
    body: JSON.stringify({ conversation_id: s.conversation_id, text, channel: "chat", ...(event ? { event } : {}) }),
  });
  if (!r.ok || !r.body) {
    const body = await r.json().catch(() => ({}));
    onEvent({ event: "error", data: { code: body?.error?.code ?? "error", message: body?.error?.message ?? "Something went wrong." } });
    return;
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let ev = "";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) ev = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (ev) onEvent({ event: ev, data: data ? JSON.parse(data) : {} } as TurnEvent);
    }
  }
}

export const pdfHref = (s: Session, card: Card) => `${API}${card.pdf_url}?token=${encodeURIComponent(s.token)}`;
export const cardStreamUrl = (s: Session) =>
  `${API}/v1/conversations/${s.conversation_id}/cards?token=${encodeURIComponent(s.token)}`;

export async function voiceAvailable(): Promise<boolean> {
  try {
    const r = await fetch(`${API}/v1/voice/availability`);
    return (await r.json()).available === true;
  } catch {
    return false;
  }
}

export async function voiceSession(s: Session) {
  const r = await fetch(`${API}/v1/voice/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
    body: JSON.stringify({ conversation_id: s.conversation_id, workflow: s.workflow }),
  });
  return json<{ conversation_id: string; voice_token: string; voice_url: string }>(r);
}

/** A call is its own conversation: core-backend creates it on the voice channel and returns both tokens. */
export async function startVoiceCall(workflow: Workflow) {
  const r = await fetch(`${API}/v1/voice/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workflow }),
  });
  const d = await json<{ conversation_id: string; voice_token: string; voice_url: string; token: string }>(r);
  const session: Session = { conversation_id: d.conversation_id, token: d.token, greeting: "", workflow };
  return { session, voice_url: d.voice_url, voice_token: d.voice_token };
}

export async function getConversation(s: Session) {
  const r = await fetch(`${API}/v1/conversations/${s.conversation_id}`, { headers: { Authorization: `Bearer ${s.token}` } });
  return json<{ messages: { role: string; text: string; channel: string }[]; cards: Card[]; verified: boolean }>(r);
}

export async function endConversation(s: Session) {
  await fetch(`${API}/v1/conversations/${s.conversation_id}/end`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
    body: JSON.stringify({ reason: "customer_closed" }),
  }).catch(() => undefined);
}

export async function sendFeedback(s: Session, csat: number) {
  await fetch(`${API}/v1/conversations/${s.conversation_id}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` },
    body: JSON.stringify({ csat }),
  }).catch(() => undefined);
}
