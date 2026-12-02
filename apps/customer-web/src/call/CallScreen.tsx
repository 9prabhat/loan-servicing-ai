import { useCallback, useEffect, useRef, useState } from "react";
import { Card, Session, VerifyResult, Workflow, cardStreamUrl, endConversation, startVoiceCall } from "../api";
import { CardView } from "../chat/CardView";
import { IdentityCard } from "../chat/IdentityCard";
import type { CallControls, CallState } from "../chat/voice";

// A voice call is its own screen and its own conversation: no chat thread here. What is said shows as live
// captions; documents the agent shares during the call appear under "On your screen".

const LABEL: Record<CallState, [string, string]> = {
  connecting: ["Connecting…", "Allow the microphone if your browser asks"],
  listening: ["Listening", "Go ahead, I'm listening"],
  user: ["Listening", "You're speaking"],
  thinking: ["Thinking…", "One moment"],
  tool: ["Working on it…", "One moment"],
  speaking: ["Speaking", "Talk over me any time to interrupt"],
  ended: ["Call ended", ""],
  error: ["Call failed", "Check your microphone and try again"],
};
const TOOL: Record<string, string> = {
  verify_identity: "Checking your details…", get_loan_summary: "Checking your loan…", get_emi_schedule: "Fetching your schedule…",
  quote_foreclosure: "Working out the closing amount…", get_statement: "Preparing your statement…", get_payments: "Checking payments…",
  get_service_requests: "Looking up your requests…", create_service_request: "Raising a request…", escalate_to_human: "Arranging a callback…",
  create_payment_link: "Creating a payment link…", record_promise_to_pay: "Noting your payment date…", get_loans: "Checking your loans…",
  email_document: "Preparing your email…",
};
const clock = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};

interface Line { id: number; who: "you" | "agent"; text: string; live: boolean }
let seq = 0;

export function CallScreen({ workflow, onClose, onChat }: { workflow: Workflow; onClose: () => void; onChat: () => void }) {
  const [session, setSession] = useState<Session | null>(null);
  const [state, setState] = useState<CallState>("connecting");
  const [tool, setTool] = useState<string | undefined>();
  const [startedAt] = useState(Date.now());
  const [endedAt, setEndedAt] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  const [muted, setMuted] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [cards, setCards] = useState<Card[]>([]);
  const [verified, setVerified] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const controls = useRef<CallControls | null>(null);
  const stream = useRef<EventSource | null>(null);
  const liveYou = useRef<{ id: number; settled: string } | null>(null);
  const liveAgent = useRef<number | null>(null);
  const started = useRef(false);

  const setLine = (id: number, fn: (l: Line) => Line) => setLines((ls) => ls.map((l) => (l.id === id ? fn(l) : l)));
  const settle = (id: number | null) => id !== null && setLine(id, (l) => ({ ...l, live: false }));

  const finish = useCallback(async () => {
    const c = controls.current;
    controls.current = null;
    if (c) await c.hangup().catch(() => undefined);
    stream.current?.close();
    setEndedAt((e) => e ?? Date.now());
  }, []);

  useEffect(() => {
    if (started.current) return;               // StrictMode runs effects twice in development; one call only
    started.current = true;
    (async () => {
      try {
        const { session: s, voice_url, voice_token } = await startVoiceCall(workflow);
        setSession(s);
        const es = new EventSource(cardStreamUrl(s));
        stream.current = es;
        es.addEventListener("card", (m) => {
          const card = JSON.parse((m as MessageEvent).data) as Card;
          setCards((cs) => (cs.some((c) => c.card_id === card.card_id) ? cs
            : card.kind === "identity" ? [...cs.filter((c) => c.kind !== "identity"), card] : [...cs, card]));
        });
        const { startCall } = await import("../chat/voice");
        controls.current = await startCall(s, voice_url, voice_token, {
          onState: (st, detail) => {
            setState(st);
            if (st === "tool") setTool(detail?.tool);
            if (st === "ended" || st === "error") void finish();
          },
          onUser: (text, final) => {
            if (!liveYou.current) {
              const id = ++seq;
              liveYou.current = { id, settled: "" };
              setLines((ls) => [...ls, { id, who: "you", text, live: true }]);
            }
            const cur = liveYou.current;
            const shown = `${cur.settled} ${text}`.trim();
            if (final) cur.settled = shown;
            setLine(cur.id, (l) => ({ ...l, text: shown }));
          },
          onAgent: (text, startsReply) => {
            if (liveYou.current) { settle(liveYou.current.id); liveYou.current = null; }
            if (startsReply && liveAgent.current !== null) { settle(liveAgent.current); liveAgent.current = null; }
            if (liveAgent.current === null) {
              const id = ++seq;
              liveAgent.current = id;
              setLines((ls) => [...ls, { id, who: "agent", text, live: true }]);
              return;
            }
            setLine(liveAgent.current, (l) => ({ ...l, text: `${l.text} ${text}` }));
          },
          onAgentDone: () => { settle(liveAgent.current); liveAgent.current = null; },
          onVerified: () => setVerified(true),
        });
      } catch (e) {
        setFailure((e as Error).message);
        setState("error");
        void finish();
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Hang up if the screen goes away (for example the customer opens chat from the page), but not on React's
  // development double-mount: a remount within the same tick cancels the pending hang-up.
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      setTimeout(() => { if (!mounted.current) void finish(); }, 0);
    };
  }, [finish]);

  const live = endedAt === null && state !== "error";
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [live]);

  // The identity form is on screen: hold the agent's "are you still there?" while it's used.
  const formOpen = live && !verified && cards.some((c) => c.kind === "identity");
  useEffect(() => {
    if (state !== "connecting") controls.current?.send("ui_busy", { busy: formOpen });
  }, [formOpen, state]);

  const onVerify = (r: VerifyResult) => {
    if (r.status !== "matched") return;
    setVerified(true);
    controls.current?.send("identity_verified");      // the agent answers the pending question aloud
  };

  async function hangUp() {
    await finish();
    if (session) await endConversation(session);
  }

  const toggleMute = () => {
    controls.current?.setMuted(!muted);
    setMuted(!muted);
  };

  const [title, sub] = live ? LABEL[state] : state === "error" ? LABEL.error : LABEL.ended;
  const statusText = live && state === "tool" ? TOOL[tool ?? ""] ?? title : title;
  const shared = cards.filter((c) => c.kind !== "identity");
  const identity = !verified && live ? cards.find((c) => c.kind === "identity") : undefined;
  return (
    <section className="callscreen" aria-label="Voice call with Lumen assistant">
      <header className="cs-head">
        <div className="avatar">L</div>
        <div className="w-title">
          <div>Lumen assistant {verified && <span className="vbadge">✓ Verified</span>}</div>
          <small>{live ? <><span className="rec" /> Voice call · {clock(now - startedAt)}</> : "Voice call"}</small>
        </div>
        <button className="icon" onClick={async () => { await hangUp(); onClose(); }} aria-label="Close" title="End and close">✕</button>
      </header>

      <div className={`cs-stage s-${live ? state : "ended"}${muted ? " muted" : ""}`}>
        <div className="orb big" aria-hidden><span /><span /><span /><span /><span /></div>
        <div className="cs-status" role="status" aria-live="polite">
          <b>{statusText}</b>
          <small>{failure ?? (live ? (muted ? "You're muted" : sub) : `Duration ${clock((endedAt ?? now) - startedAt)}`)}</small>
        </div>
      </div>

      <div className="cs-captions" aria-label="Live captions" ref={(el) => { if (el) el.scrollTop = el.scrollHeight; }}>
        {lines.length === 0 && <p className="muted center">Captions appear here as you talk.</p>}
        {lines.slice(-6).map((l) => (
          <p key={l.id} className={`cap ${l.who}${l.live ? " live" : ""}`}><b>{l.who === "you" ? "You" : "Assistant"}</b> {l.text}</p>
        ))}
      </div>

      {(identity || shared.length > 0) && (
        <div className="cs-shared">
          <div className="cs-label">On your screen</div>
          {identity && session && (
            <>
              <p className="muted small">Prefer to type? Confirm your details here instead of saying them.</p>
              <IdentityCard session={session} workflow={workflow} onResult={onVerify} />
            </>
          )}
          {session && shared.map((c) => <CardView key={c.card_id} card={c} session={session} />)}
        </div>
      )}

      <footer className="cs-controls">
        {live ? (
          <>
            <button className={`mute big ${muted ? "on" : ""}`} onClick={toggleMute} aria-pressed={muted} disabled={state === "connecting"}>
              {muted ? "Unmute" : "Mute"}
            </button>
            <button className="endcall big" onClick={() => void hangUp()}>End call</button>
          </>
        ) : (
          <>
            <button className="btn btn-ghost" onClick={onChat}>Chat instead</button>
            <button className="btn btn-primary" onClick={onClose}>Close</button>
          </>
        )}
      </footer>
    </section>
  );
}
