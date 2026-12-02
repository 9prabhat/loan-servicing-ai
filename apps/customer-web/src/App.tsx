import { useEffect, useState } from "react";
import { Workflow, voiceAvailable } from "./api";
import { CallScreen } from "./call/CallScreen";
import { ChatWidget } from "./chat/ChatWidget";

const TILES = [
  { h: "EMIs and dues", q: "“When is my next EMI?”" },
  { h: "Close your loan", q: "“How much to close my home loan today?”" },
  { h: "Documents", q: "“Show my full EMI schedule”" },
  { h: "Requests", q: "“My payment isn't showing”" },
];

export default function App() {
  // Chat and call are separate screens and separate conversations.
  const [open, setOpen] = useState<{ workflow: Workflow; mode: "chat" | "call"; n: number } | null>(null);
  const show = (workflow: Workflow, mode: "chat" | "call") => setOpen((o) => ({ workflow, mode, n: (o?.n ?? 0) + 1 }));
  const [voiceOk, setVoiceOk] = useState<boolean | null>(null);
  useEffect(() => { voiceAvailable().then(setVoiceOk); }, []);

  return (
    <div className="page">
      <nav className="nav">
        <div className="brand"><span className="logo">L</span> Lumen Finance</div>
        <div className="links"><a>Home loans</a><a>Personal loans</a><a>Auto loans</a><a className="on">Loan help</a></div>
      </nav>
      <main className="hero">
        <div className="hero-copy">
          <div className="eyebrow">Loan help, any hour</div>
          <h1>Ask about your loan. Get the exact figure.</h1>
          <p className="lede">
            Next EMI, what's left to pay, the amount to close your loan, or your full EMI schedule and statement, right in the chat.
            No login needed: give your loan number, mobile or email, confirm your date of birth, then ask in your
            own words by chat or by voice.
          </p>
          <div className="cta">
            <button className="btn btn-primary btn-lg" onClick={() => show("loan_servicing", "chat")}>Chat with us</button>
            <div>
              <button className="btn btn-ghost btn-lg" disabled={!voiceOk} onClick={() => show("loan_servicing", "call")}>
                Call from your browser
              </button>
              {voiceOk === false && <div className="hint"><b>Voice unavailable.</b> Chat works as usual.</div>}
            </div>
          </div>
          <ul className="trust">
            <li>No login or account needed</li>
            <li>Figures from your loan account</li>
            <li>Schedules and statements in the chat, as PDF too</li>
          </ul>
          <div className="tiles">
            {TILES.map((t) => <div key={t.h} className="tile"><b>{t.h}</b><span>{t.q}</span></div>)}
          </div>
          <button className="banner" onClick={() => show("collections", "chat")}>
            <b>Missed an EMI?</b> Sort it out in chat: pick a date that works, or pay now. →
          </button>
        </div>
        <aside className="hero-side">
          {open?.mode === "chat" ? (
            <ChatWidget key={open.n} workflow={open.workflow} onClose={() => setOpen(null)} onStartCall={() => show(open.workflow, "call")} />
          ) : open?.mode === "call" ? (
            <CallScreen key={open.n} workflow={open.workflow} onClose={() => setOpen(null)} onChat={() => show(open.workflow, "chat")} />
          ) : (
            <div className="placeholder">
              <div className="avatar big">L</div>
              <p>Your answers appear here.</p>
              <button className="btn btn-primary" onClick={() => show("loan_servicing", "chat")}>Start a chat</button>
            </div>
          )}
        </aside>
      </main>
      <footer className="foot">
        Lumen Finance is a fictional lender for a demonstration. The assistant is an AI; conversations are recorded. All data is synthetic.
      </footer>
    </div>
  );
}
