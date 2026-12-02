import { useState } from "react";
import { api, patch, when } from "../api";
import { Badge, Page, State, STATUS_TONE, useLoad } from "../ui";

const NEXT: Record<string, string[]> = {
  new: ["assigned", "in_progress", "resolved"], assigned: ["in_progress", "resolved"], in_progress: ["pending_customer", "resolved"],
  pending_customer: ["in_progress", "resolved"], resolved: ["closed", "in_progress"], closed: [],
};

export function Requests() {
  const [status, setStatus] = useState("open");
  const { data, error, loading, reload } = useLoad(() => api(`/v1/admin/service-requests?limit=200${status ? `&status=${status}` : ""}`), [status]);
  const [sel, setSel] = useState<any>(null);
  return (
    <Page title="Service requests" sub="Raised by the agent when a person must act. A repeat of an open request is merged into it."
          actions={<select className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="open">Open</option><option value="">All</option><option value="resolved">Resolved</option><option value="closed">Closed</option>
          </select>}>
      <State loading={loading && !data} error={error} />
      <div className="cols">
        {data && (
          <table className="grid">
            <thead><tr><th>Request</th><th>Category</th><th>Loan</th><th>Status</th><th>Priority</th><th>Via</th><th>Raised</th><th>SLA due</th></tr></thead>
            <tbody>{data.items.map((r: any) => {
              const late = !["resolved", "closed"].includes(r.status) && new Date(r.sla_due_at) < new Date();
              return (
                <tr key={r.sr_id} className={`click ${sel?.sr_id === r.sr_id ? "sel" : ""}`} onClick={() => setSel(r)}>
                  <td className="mono">{r.sr_id}</td><td>{r.category.replaceAll("_", " ")}</td><td className="mono">{r.loan_id ?? "—"}</td>
                  <td><Badge tone={STATUS_TONE[r.status]}>{r.status.replace("_", " ")}</Badge></td><td>{r.priority}</td><td>{r.created_via}</td>
                  <td>{when(r.created_at)}</td><td className={late ? "bad" : ""}>{when(r.sla_due_at)}{late ? " · late" : ""}</td>
                </tr>);
            })}</tbody>
          </table>
        )}
        {sel && <RequestPanel key={sel.sr_id} sr={sel} onChange={(r) => { setSel(r); reload(); }} />}
      </div>
    </Page>
  );
}

function RequestPanel({ sr, onChange }: { sr: any; onChange: (r: any) => void }) {
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function act(body: any) {
    try { onChange(await patch(`/v1/admin/service-requests/${sr.sr_id}`, body)); setNote(""); setErr(null); }
    catch (e) { setErr((e as Error).message); }
  }
  return (
    <section className="panel stack-sm side-panel">
      <h2 className="mono">{sr.sr_id}</h2>
      <div><Badge tone={STATUS_TONE[sr.status]}>{sr.status}</Badge> · {sr.category.replaceAll("_", " ")} · expected within {sr.sla_hours} h</div>
      <p className="desc">{sr.description}</p>
      {sr.resolution_note && <div className="ok-box"><b>Resolution:</b> {sr.resolution_note}</div>}
      <h3>Timeline</h3>
      <ol className="timeline">{(sr.events ?? []).map((e: any, i: number) => (
        <li key={i}><b>{e.to_status ? e.to_status.replace("_", " ") : "note"}</b> · {e.actor} · {when(e.at)}{e.note && <div className="muted">{e.note}</div>}</li>))}
      </ol>
      <textarea className="input" rows={3} placeholder="Note or resolution" value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="row wrap">
        {NEXT[sr.status]?.map((s) => (
          <button key={s} className={`btn ${s === "resolved" ? "primary" : ""}`}
                  onClick={() => act({ status: s, note: note || undefined, resolution_note: s === "resolved" ? note || undefined : undefined })}>
            {s === "in_progress" && sr.status === "resolved" ? "Reopen" : `Move to ${s.replace("_", " ")}`}
          </button>))}
        <button className="btn" disabled={!note} onClick={() => act({ note })}>Add note</button>
      </div>
      {err && <div className="alert">{err}</div>}
    </section>
  );
}
