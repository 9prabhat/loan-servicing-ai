import { useState } from "react";
import { Session, VerifyResult, Workflow, verify } from "../api";

type Kind = "loan_number" | "mobile" | "email";
const LABEL: Record<Kind, string> = { loan_number: "Loan number", mobile: "Mobile", email: "Email" };
const PLACEHOLDER: Record<Kind, string> = { loan_number: "e.g. HL-0042-7781", mobile: "10-digit mobile", email: "you@example.com" };

// Synthetic demo personas (seed data) so the live demo can fill the form in one click.
const DEMO = {
  loan_servicing: { kind: "loan_number" as Kind, id: "HL-0042-7781", dob: "1989-08-14" },
  collections: { kind: "mobile" as Kind, id: "9987051247", dob: "1992-02-03" },
};
const SHOW_DEMO = import.meta.env.VITE_DEMO_FILL !== "false";

export function IdentityCard({ session, workflow, onResult }: {
  session: Session; workflow: Workflow; onResult: (r: VerifyResult) => void;
}) {
  const demo = DEMO[workflow];
  const [step, setStep] = useState<1 | 2>(1);
  const [kind, setKind] = useState<Kind>("loan_number");
  const [identifier, setIdentifier] = useState("");
  const [dob, setDob] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [locked, setLocked] = useState<number | null>(null);

  async function confirm() {
    setBusy(true);
    setMessage(null);
    try {
      const r = await verify(session, { identifier, date_of_birth: dob });
      if (r.status === "not_matched") {
        setMessage(`Those details don't match our records. ${r.tries_left} ${r.tries_left === 1 ? "try" : "tries"} left.`);
      } else if (r.status === "locked") {
        setLocked(r.retry_after_minutes);
      }
      onResult(r);
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (locked !== null) {
    return (
      <div className="card idcard">
        <div className="card-title">Verification paused</div>
        <p className="muted">
          I couldn't verify you, so I can't share loan details right now. You can try again in about {locked} minutes,
          or call our helpline and ask for a callback.
        </p>
      </div>
    );
  }

  return (
    <div className="card idcard">
      {step === 1 ? (
        <>
          <div className="card-title">Loan number, registered mobile or email</div>
          <div className="seg" role="tablist">
            {(Object.keys(LABEL) as Kind[]).map((k) => (
              <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? "on" : ""}
                      onClick={() => { setKind(k); setIdentifier(""); }}>{LABEL[k]}</button>
            ))}
          </div>
          <input className="input" value={identifier} placeholder={PLACEHOLDER[kind]} autoFocus
                 inputMode={kind === "mobile" ? "numeric" : undefined}
                 onChange={(e) => setIdentifier(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && identifier.trim() && setStep(2)} />
          <div className="row">
            <button className="btn btn-primary" disabled={!identifier.trim()} onClick={() => setStep(2)}>Continue</button>
            {SHOW_DEMO && (
              <button className="link small" onClick={() => { setKind(demo.kind); setIdentifier(demo.id); }}>
                Demo: fill {LABEL[demo.kind].toLowerCase()}
              </button>
            )}
          </div>
        </>
      ) : (
        <>
          <div className="card-title">Confirm it's you</div>
          <div className="card-sub">{LABEL[kind]} {identifier}</div>
          <label className="field">
            <span>Date of birth</span>
            <input className="input" type="date" value={dob} max="2010-12-31" onChange={(e) => setDob(e.target.value)}
                   onKeyDown={(e) => e.key === "Enter" && dob && confirm()} />
          </label>
          {message && <div className="warn">{message}</div>}
          <div className="row">
            <button className="btn btn-primary" disabled={busy || !dob} onClick={confirm}>
              {busy ? "Checking…" : "Confirm"}
            </button>
            <button className="link small" onClick={() => { setStep(1); setMessage(null); }}>Use a different loan number, mobile or email</button>
          </div>
          {SHOW_DEMO && (
            <div className="demo">
              <button className="chip" onClick={() => setDob(demo.dob)}>Demo: correct details</button>
              <button className="chip" onClick={() => setDob("1990-01-01")}>Demo: wrong details</button>
            </div>
          )}
          <p className="fineprint">We match these with our records and never show them back. Three wrong tries pause checks for 30 minutes.</p>
        </>
      )}
    </div>
  );
}
