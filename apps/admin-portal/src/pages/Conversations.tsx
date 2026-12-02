import { api, ms, post, when } from "../api";
import { Badge, Page, State, STATUS_TONE, useLoad } from "../ui";

export function Conversations() {
  const { data, error, loading } = useLoad(() => api("/v1/admin/conversations?limit=100"));
  return (
    <Page title="Conversations" sub="Every chat and call, with what the customer asked, what the agent did, and how it went.">
      <State loading={loading && !data} error={error} />
      {data && (
        <table className="grid">
          <thead><tr><th>Started</th><th>Workflow</th><th>Channel</th><th>Customer</th><th>Turns</th><th>Outcome</th><th>Sentiment</th><th>CSAT</th><th>Summary</th></tr></thead>
          <tbody>
            {data.items.map((c: any) => (
              <tr key={c.conversation_id} className="click" onClick={() => (location.hash = `#/conversations/${c.conversation_id}`)}>
                <td>{when(c.started_at)}</td>
                <td>{c.workflow === "collections" ? "Collections" : "Servicing"}</td>
                <td><Badge tone={c.channel === "voice" ? "violet" : "grey"}>{c.channel}</Badge></td>
                <td>{c.verified ? <>{c.first_name} <span className="muted">{c.customer_id}</span></> : <span className="muted">not verified</span>}</td>
                <td className="num">{c.turns}</td>
                <td>{c.resolution ? <Badge tone={STATUS_TONE[c.resolution]}>{c.resolution.replace("_", " ")}</Badge> : <span className="muted">{c.status}</span>}</td>
                <td>{c.sentiment_end ? <Badge tone={STATUS_TONE[c.sentiment_end]}>{c.sentiment_end}</Badge> : "—"}</td>
                <td className="num">{c.csat ?? "—"}</td>
                <td className="clip">{c.summary ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Page>
  );
}

export function ConversationDetail({ id }: { id: string }) {
  const { data: d, error, loading, reload } = useLoad(() => api(`/v1/admin/conversations/${id}`), [id]);
  if (!d) return <Page title="Conversation"><State loading={loading} error={error} /></Page>;
  const calls = (turn: string) => d.tool_calls.filter((t: any) => t.turn_id === turn);
  const turnOf = (tid: string) => d.turns.find((t: any) => t.turn_id === tid);
  const ins = d.insights;
  return (
    <Page title={`${d.first_name ?? "Unverified caller"} · ${d.workflow === "collections" ? "Collections" : "Loan servicing"}`}
          sub={<>{d.conversation_id} · {d.channel} · model {d.model} · started {when(d.started_at)} {d.status === "ended" && <>· ended ({d.end_reason})</>}</>}
          actions={<><a className="btn" href="#/conversations">Back</a><button className="btn" onClick={async () => { await post(`/v1/admin/conversations/${id}/insights`, {}); reload(); }}>Regenerate insights</button></>}>
      <div className="cols">
        <section className="panel transcript">
          <h2>Transcript</h2>
          {d.messages.map((m: any, i: number) => {
            const t = m.role === "assistant" && m.turn_id ? turnOf(m.turn_id) : null;
            return (
              <div key={i} className={`msg ${m.role}`}>
                {m.role === "assistant" && m.turn_id && calls(m.turn_id).length > 0 && (
                  <div className="chips">{calls(m.turn_id).map((c: any) => (
                    <span key={c.id} className={`toolchip ${c.status}`} title={JSON.stringify(c.args)}>{c.tool} · {c.status} · {ms(c.latency_ms)}</span>))}
                  </div>
                )}
                <div className={`bubble ${m.role}`}>
                  {m.redacted ? <i className="muted">{m.text}</i> : m.text}
                  {m.spoken_text !== null && m.spoken_text !== undefined && <div className="muted small">Caller heard only: “{m.spoken_text}”</div>}
                </div>
                <div className="meta">
                  {m.channel} · {when(m.at)}
                  {t && <> · first text {ms(t.first_text_ms)} · {t.gate_refusals ? <b className="bad">{t.gate_refusals} figure refused</b> : "figures checked ✓"}
                    {t.trace_id && <> · <a href={`#/traces/${t.trace_id}`}>trace</a></>}</>}
                </div>
              </div>
            );
          })}
        </section>
        <section className="stack">
          <div className="panel">
            <h2>Insights</h2>
            {ins ? (
              <>
                <p>{ins.summary}</p>
                <dl className="kv">
                  <dt>Outcome</dt><dd><Badge tone={STATUS_TONE[ins.resolution]}>{ins.resolution?.replace("_", " ")}</Badge></dd>
                  <dt>Sentiment</dt><dd>{ins.sentiment_start} → {ins.sentiment_end}</dd>
                  <dt>Intents</dt><dd>{(ins.intents ?? []).join(", ") || "—"}</dd>
                  <dt>CSAT</dt><dd>{ins.csat ?? "—"}{ins.feedback ? ` · “${ins.feedback}”` : ""}</dd>
                  {Object.entries(ins.workflow_fields ?? {}).flatMap(([k, v]) => [<dt key={`${k}-k`}>{k.replace("_", " ")}</dt>, <dd key={`${k}-v`}>{String(v ?? "—")}</dd>])}
                </dl>
                <div className="muted small">by {ins.generated_by} · {when(ins.generated_at)}</div>
              </>
            ) : <p className="muted">Generated when the conversation ends or after 10 quiet minutes.</p>}
          </div>
          <div className="panel">
            <h2>Identity checks</h2>
            {d.identity_checks.length ? d.identity_checks.map((c: any, i: number) => (
              <div key={i} className="line"><Badge tone={STATUS_TONE[c.outcome]}>{c.outcome}</Badge> try {c.try_no} · {c.identifier_type} · {c.channel} · {when(c.at)}</div>
            )) : <p className="muted">None</p>}
            <div className="muted small">Only outcomes are stored; identifiers as hashes, never dates of birth or names.</div>
          </div>
          <div className="panel">
            <h2>Cards and emails</h2>
            {d.cards.filter((c: any) => c.kind !== "identity").map((c: any) => (
              <div key={c.card_id} className="line">{c.title} {c.pdf_downloaded_at && <Badge tone="green">PDF downloaded</Badge>}</div>))}
            {d.emails.map((e: any, i: number) => <div key={i} className="line">✉ {e.document} to {e.to} · <Badge tone={e.status === "sent" ? "green" : "red"}>{e.status}</Badge></div>)}
            {!d.cards.length && !d.emails.length && <p className="muted">None</p>}
          </div>
          {d.voice_metrics.length > 0 && (
            <div className="panel">
              <h2>Voice turns</h2>
              <table className="grid compact"><thead><tr><th>STT</th><th>LLM</th><th>TTS</th><th>End to end</th></tr></thead>
                <tbody>{d.voice_metrics.map((v: any) => <tr key={v.turn_id}><td>{ms(v.stt_ms)}</td><td>{ms(v.llm_ttfb_ms)}</td><td>{ms(v.tts_ttfb_ms)}</td><td><b>{ms(v.e2e_ms)}</b>{v.interrupted ? " · barge-in" : ""}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </Page>
  );
}
