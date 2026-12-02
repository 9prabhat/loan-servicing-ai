import { useState } from "react";
import { api, ms, when } from "../api";
import { Badge, Page, State, useLoad } from "../ui";

const GROUPS = [["turn", "Turns"], ["model", "LLM"], ["tool", "Tools"], ["integration", "Integrations"], ["route", "API routes"], ["sql", "SQL"], ["voice", "Voice"]] as const;
const TARGETS: Record<string, number> = { "chat · first text": 1500, "voice · first text": 1200, e2e_ms: 1800 };

function Bars({ rows }: { rows: any[] }) {
  const max = Math.max(1, ...rows.map((r) => r.p95 ?? 0), ...rows.map((r) => TARGETS[r.key] ?? 0));
  return (
    <div className="bars">
      {rows.map((r) => (
        <div key={r.key} className="bar-row">
          <div className="bar-key" title={r.key}>{r.key}</div>
          <div className="bar-track">
            <div className="bar p95" style={{ width: `${((r.p95 ?? 0) / max) * 100}%` }} />
            <div className="bar p50" style={{ width: `${((r.p50 ?? 0) / max) * 100}%` }} />
            {TARGETS[r.key] && <div className="target" style={{ left: `${(TARGETS[r.key] / max) * 100}%` }} title={`target p95 ${TARGETS[r.key]} ms`} />}
          </div>
          <div className="bar-val">{ms(r.p50)} · <b>{ms(r.p95)}</b> <span className="muted">n={r.count}{r.errors ? ` · ${r.errors} err` : ""}</span></div>
        </div>
      ))}
      {!rows.length && <p className="muted">No data in this window yet.</p>}
      <div className="legend"><span className="sw p50" /> p50 <span className="sw p95" /> p95 <span className="sw tgt" /> target</div>
    </div>
  );
}

export function Performance() {
  const [group, setGroup] = useState<string>("turn");
  const [win, setWin] = useState("24h");
  const sum = useLoad(() => api(`/v1/admin/metrics/summary?window=${win}`), [win]);
  const lat = useLoad(() => api(`/v1/admin/metrics/latency?group=${group}&window=${win}`), [group, win]);
  const traces = useLoad(() => api("/v1/admin/traces?limit=25"), [win]);
  const s = sum.data;
  return (
    <Page title="Performance" sub="From OpenTelemetry spans written to Postgres: every turn, LLM call, tool, HTTP and SQL call."
          actions={<select className="input" value={win} onChange={(e) => setWin(e.target.value)}>{["15m", "1h", "6h", "24h", "7d"].map((w) => <option key={w}>{w}</option>)}</select>}>
      {s && (
        <div className="tiles">
          <div className="tile"><span>Chat first text p50 / p95</span><b>{ms(s.chat_first_text_p50)} / {ms(s.chat_first_text_p95)}</b></div>
          <div className="tile"><span>Voice first text p50 / p95</span><b>{ms(s.voice_first_text_p50)} / {ms(s.voice_first_text_p95)}</b></div>
          <div className="tile"><span>Turns · conversations</span><b>{s.turns} · {s.conversations}</b></div>
          <div className={`tile ${s.gate_refusals ? "warn" : ""}`}><span>Figures refused by the gate</span><b>{s.gate_refusals}</b></div>
          <div className={`tile ${s.turn_errors ? "warn" : ""}`}><span>Turn errors</span><b>{s.turn_errors}</b></div>
          <div className="tile"><span>Tokens per turn (in / out)</span><b>{s.avg_input_tokens} / {s.avg_output_tokens}</b></div>
        </div>
      )}
      <div className="cols">
        <section className="panel">
          <div className="seg">{GROUPS.map(([k, l]) => <button key={k} className={group === k ? "on" : ""} onClick={() => setGroup(k)}>{l}</button>)}</div>
          <State loading={lat.loading && !lat.data} error={lat.error} />
          {lat.data && <Bars rows={lat.data.rows.slice(0, 18)} />}
        </section>
        <section className="panel">
          <h2>Recent turns</h2>
          <table className="grid compact">
            <thead><tr><th>When</th><th>Channel</th><th className="num">First text</th><th className="num">Total</th><th>Tools</th><th /></tr></thead>
            <tbody>{traces.data?.items.map((t: any) => (
              <tr key={t.trace_id} className="click" onClick={() => (location.hash = `#/traces/${t.trace_id}`)}>
                <td>{when(t.start_at)}</td><td>{t.channel}</td><td className="num">{ms(t.first_text_ms)}</td><td className="num">{ms(t.duration_ms)}</td>
                <td className="num">{t.tools ?? 0}</td><td>{t.status === "error" ? <Badge tone="red">error</Badge> : <a>trace →</a>}</td>
              </tr>))}
            </tbody>
          </table>
        </section>
      </div>
    </Page>
  );
}

const COLOR: Record<string, string> = { server: "#1b57d6", internal: "#6d4bd8", client: "#1c7a4b" };

export function Trace({ id }: { id: string }) {
  const { data, error, loading } = useLoad(() => api(`/v1/admin/traces/${id}`), [id]);
  const [open, setOpen] = useState<string | null>(null);
  if (!data) return <Page title="Trace"><State loading={loading} error={error} /></Page>;
  const spans = data.spans as any[];
  const byParent: Record<string, any[]> = {};
  spans.forEach((s) => { (byParent[s.parent_id ?? "root"] ??= []).push(s); });
  const ids = new Set(spans.map((s) => s.span_id));
  const roots = spans.filter((s) => !s.parent_id || !ids.has(s.parent_id));
  const ordered: { s: any; depth: number }[] = [];
  const walk = (s: any, depth: number) => { ordered.push({ s, depth }); (byParent[s.span_id] ?? []).sort((a, b) => a.offset_ms - b.offset_ms).forEach((c) => walk(c, depth + 1)); };
  roots.forEach((r) => walk(r, 0));
  const total = Math.max(...spans.map((s) => s.offset_ms + s.duration_ms));
  const turn = spans.find((s) => s.name === "agent.turn");
  return (
    <Page title="Trace" sub={<span className="mono">{id}</span>} actions={<a className="btn" href="#/performance">Back</a>}>
      {turn && (
        <div className="tiles">
          <div className="tile"><span>First text</span><b>{ms(turn.attrs["turn.first_text_ms"])}</b></div>
          <div className="tile"><span>Whole turn</span><b>{ms(turn.duration_ms)}</b></div>
          <div className="tile"><span>LLM calls · tools</span><b>{turn.attrs["turn.llm_calls"]} · {turn.attrs["turn.tool_calls"]}</b></div>
          <div className="tile"><span>Model</span><b className="small">{turn.attrs["llm.model"]}</b></div>
          <div className="tile"><span>Gate refusals</span><b>{turn.attrs["turn.gate_refusals"] ?? 0}</b></div>
        </div>
      )}
      <section className="panel waterfall">
        <div className="wf-scale"><span>0</span><span>{ms(total / 2)}</span><span>{ms(total)}</span></div>
        {ordered.map(({ s, depth }) => (
          <div key={s.span_id}>
            <div className="wf-row click" onClick={() => setOpen(open === s.span_id ? null : s.span_id)}>
              <div className="wf-name" style={{ paddingLeft: depth * 14 }} title={s.name}>{s.name}</div>
              <div className="wf-track">
                <div className={`wf-bar ${s.status === "error" ? "err" : ""}`}
                     style={{ left: `${(s.offset_ms / total) * 100}%`, width: `${Math.max(0.4, (s.duration_ms / total) * 100)}%`, background: COLOR[s.kind] ?? "#5a6780" }} />
              </div>
              <div className="wf-ms">{ms(s.duration_ms)}</div>
            </div>
            {open === s.span_id && <pre className="attrs">{JSON.stringify(s.attrs, null, 2)}</pre>}
          </div>
        ))}
        <div className="legend"><span className="sw" style={{ background: COLOR.server }} /> request <span className="sw" style={{ background: COLOR.internal }} /> runtime <span className="sw" style={{ background: COLOR.client }} /> HTTP, SQL</div>
      </section>
    </Page>
  );
}
