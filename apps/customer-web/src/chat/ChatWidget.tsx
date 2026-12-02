import { useCallback, useEffect, useRef, useState } from "react";
import {
  Card, Session, TurnEvent, VerifyResult, Workflow, endConversation, sendFeedback, sendTurn, startConversation, voiceAvailable,
} from "../api";
import { CardView } from "./CardView";
import { IdentityCard } from "./IdentityCard";

// Chat only. A voice call is a separate screen and a separate conversation (see call/CallScreen.tsx).
type Item =
  | { id: string; type: "agent"; text: string; live?: boolean }
  | { id: string; type: "user"; text: string }
  | { id: string; type: "card"; card: Card }
  | { id: string; type: "verified"; text: string }
  | { id: string; type: "error"; text: string };

const CHIPS: Record<Workflow, { label: string; ask: string }[]> = {
  loan_servicing: [
    { label: "Next EMI", ask: "When is my next EMI on the home loan?" },
    { label: "Full EMI schedule", ask: "Show me my full EMI schedule for the home loan." },
    { label: "Close my loan", ask: "How much do I need to close my home loan today?" },
    { label: "Statement", ask: "Can I get my home loan statement for this financial year?" },
    { label: "Payment not showing", ask: "I paid my personal loan EMI on 5 Nov but it still shows due." },
    { label: "Request status", ask: "Any update on my request from last month?" },
  ],
  collections: [
    { label: "I can pay on 1 Dec", ask: "Salary got delayed, I can pay on 1 December." },
    { label: "What do I owe?", ask: "How much is overdue on my loan?" },
    { label: "Talk to a person", ask: "I want to talk to a person." },
  ],
};
const TOOL_STATUS: Record<string, string> = {
  verify_identity: "Checking your details…", get_loan_summary: "Checking your loan…", get_emi_schedule: "Fetching your schedule…",
  quote_foreclosure: "Working out the closing amount…", get_statement: "Preparing your statement…", get_payments: "Checking payments…",
  get_service_requests: "Looking up your requests…", create_service_request: "Raising a request…", escalate_to_human: "Arranging a callback…",
  create_payment_link: "Creating a payment link…", record_promise_to_pay: "Noting your payment date…", get_loans: "Checking your loans…",
};

let seq = 0;
const nid = () => `i${++seq}`;

export function ChatWidget({ workflow, onClose, onStartCall }: { workflow: Workflow; onClose: () => void; onStartCall: () => void }) {
  const [session, setSession] = useState<Session | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [verified, setVerified] = useState(false);
  const [voiceOk, setVoiceOk] = useState(false);
  const [rated, setRated] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const anchor = useRef<string | null>(null);

  const push = useCallback((it: Item) => setItems((xs) => [...xs, it]), []);

  useEffect(() => {
    let alive = true;
    startConversation(workflow).then((s) => {
      if (!alive) return;
      setSession(s);
      setItems([{ id: nid(), type: "agent", text: s.greeting }]);
    }).catch((e) => setItems([{ id: nid(), type: "error", text: `Couldn't start the chat: ${(e as Error).message}` }]));
    voiceAvailable().then((ok) => alive && setVoiceOk(ok));
    return () => { alive = false; };
  }, [workflow]);

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" }); }, [items, status]);

  const handle = useCallback((e: TurnEvent) => {
    switch (e.event) {
      case "tool_started":
        setStatus(TOOL_STATUS[e.data.tool] ?? "One moment…");
        break;
      case "text":
        setStatus(null);
        setItems((xs) => {
          // One reply bubble per turn, placed straight after the customer's message so cards follow it.
          const live = xs.findIndex((x) => x.type === "agent" && x.live);
          if (live >= 0) {
            const b = xs[live] as Extract<Item, { type: "agent" }>;
            return [...xs.slice(0, live), { ...b, text: `${b.text} ${e.data.text}` }, ...xs.slice(live + 1)];
          }
          const at = xs.findIndex((x) => x.id === anchor.current) + 1 || xs.length;
          return [...xs.slice(0, at), { id: nid(), type: "agent", text: e.data.text, live: true }, ...xs.slice(at)];
        });
        break;
      case "card":
        setItems((xs) => {
          const kept = e.data.kind === "identity" ? xs.filter((x) => !(x.type === "card" && x.card.kind === "identity")) : xs;
          return [...kept, { id: nid(), type: "card", card: e.data }];
        });
        break;
      case "verified":
        setVerified(true);
        break;
      case "error":
        setStatus(null);
        push({ id: nid(), type: "error", text: e.data.message });
        break;
      case "done":
        setStatus(null);
        setItems((xs) => xs.map((x) => (x.type === "agent" && x.live ? { ...x, live: false } : x)));
        break;
    }
  }, [push]);

  const ask = useCallback(async (text: string, event?: "verified") => {
    if (!session || busy) return;
    if (text) {
      const id = nid();
      anchor.current = id;
      push({ id, type: "user", text });
    }
    setBusy(true);
    setStatus("Thinking…");
    try {
      await sendTurn(session, text, handle, event);
    } catch {
      push({ id: nid(), type: "error", text: "Connection lost. Please try again." });
    } finally {
      setBusy(false);
      setStatus(null);
    }
  }, [session, busy, handle, push]);

  const onVerify = useCallback((r: VerifyResult) => {
    if (r.status !== "matched") return;
    setVerified(true);
    const id = nid();
    anchor.current = id;
    setItems((xs) => [...xs.filter((x) => !(x.type === "card" && x.card.kind === "identity")),
      { id, type: "verified", text: "Verified · details matched" }]);
    setTimeout(() => ask("", "verified"), 0);
  }, [ask]);

  async function close() {
    if (session) await endConversation(session);
    onClose();
  }

  async function toCall() {
    if (session) await endConversation(session);
    onStartCall();
  }

  const userTurns = items.filter((x) => x.type === "user").length;
  return (
    <section className="widget" aria-label="Lumen assistant chat">
      <header className="w-head">
        <div className="avatar">L</div>
        <div className="w-title">
          <div>Lumen assistant {verified && <span className="vbadge" title="Identity verified">✓ Verified</span>}</div>
          <small>AI assistant · no login needed</small>
        </div>
        <button className="callbtn" disabled={!voiceOk} onClick={() => void toCall()}
                title={voiceOk ? "Start a voice call instead (a separate conversation)" : "Voice unavailable · chat works as usual"}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z" />
          </svg>
          {voiceOk ? "Call" : "Voice off"}
        </button>
        <button className="icon" onClick={close} aria-label="Close chat" title="End chat">✕</button>
      </header>
      <div className="w-body" ref={scroller} role="log" aria-live="polite" aria-relevant="additions">
        {items.map((it) => {
          switch (it.type) {
            case "user": return <div key={it.id} className="bubble me">{it.text}</div>;
            case "agent": return <div key={it.id} className="bubble bot">{it.text}</div>;
            case "verified": return <div key={it.id} className="verified">✓ {it.text}</div>;
            case "error": return <div key={it.id} className="bubble err">{it.text}</div>;
            case "card":
              if (it.card.kind === "identity") {
                return session && !verified ? <IdentityCard key={it.id} session={session} workflow={workflow} onResult={onVerify} /> : null;
              }
              return session ? <CardView key={it.id} card={it.card} session={session} /> : null;
          }
        })}
        {status && <div className="typing"><span /><span /><span /> {status}</div>}
        {userTurns === 0 && session && (
          <div className="chips">{CHIPS[workflow].map((c) => <button key={c.label} className="chip" onClick={() => ask(c.ask)}>{c.label}</button>)}</div>
        )}
        {userTurns >= 3 && !rated && verified && (
          <div className="rate">How was this chat?{[1, 2, 3, 4, 5].map((n) => (
            <button key={n} className="star" onClick={() => { setRated(true); if (session) void sendFeedback(session, n); }}>{n}★</button>))}
          </div>
        )}
      </div>
      <form className="w-input" onSubmit={(e) => { e.preventDefault(); const t = input.trim(); if (t) { setInput(""); void ask(t); } }}>
        <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask about your loan" disabled={!session} aria-label="Message" />
        <button className="btn btn-primary" disabled={!input.trim() || busy}>Send</button>
      </form>
    </section>
  );
}
