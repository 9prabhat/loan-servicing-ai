import { useState } from "react";
import { api, ms, put, post } from "../api";
import { Page, State, useLoad } from "../ui";

export function Models() {
  const { data, error, loading, reload } = useLoad(() => api("/v1/admin/models"));
  const [test, setTest] = useState<Record<string, any>>({});
  const [msg, setMsg] = useState<string | null>(null);
  if (!data) return <Page title="AI model"><State loading={loading} error={error} /></Page>;
  const offered = data.offered as any[];
  async function choose(channel: string, provider: string, model: string, effort: string | null) {
    try { await put("/v1/admin/models", { channel, provider, model, effort }); setMsg(`${channel}: ${provider}/${model} applies from the next turn.`); reload(); }
    catch (e) { setMsg((e as Error).message); }
  }
  return (
    <Page title="AI model" sub={data.note}>
      {msg && <div className="ok-box">{msg}</div>}
      <div className="cols">
        {(["chat", "voice"] as const).map((ch) => {
          const sel = data.selection[ch];
          const prov = offered.find((p) => p.provider === sel.provider) ?? offered[0];
          return (
            <section key={ch} className="panel form">
              <h2>{ch === "chat" ? "Chat" : "Voice"}</h2>
              <label className="field"><span>Provider</span>
                <select className="input" value={sel.provider} onChange={(e) => { const p = offered.find((o) => o.provider === e.target.value); choose(ch, p.provider, p.models[0], p.efforts.length ? "low" : null); }}>
                  {offered.map((p) => <option key={p.provider} value={p.provider}>{p.label}</option>)}
                </select></label>
              <label className="field"><span>Model</span>
                <select className="input" value={sel.model} onChange={(e) => choose(ch, sel.provider, e.target.value, sel.effort)}>
                  {prov.models.map((m: string) => <option key={m}>{m}</option>)}
                </select></label>
              {prov.efforts.length > 0 && (
                <label className="field"><span>Effort</span>
                  <select className="input" value={sel.effort ?? "low"} onChange={(e) => choose(ch, sel.provider, sel.model, e.target.value)}>
                    {prov.efforts.map((x: string) => <option key={x}>{x}</option>)}
                  </select></label>
              )}
              <div className="row">
                <button className="btn" onClick={async () => setTest({ ...test, [ch]: await post("/v1/admin/models/test", { provider: sel.provider, model: sel.model }) })}>Test</button>
                {test[ch] && (test[ch].ok ? <span>First token {ms(test[ch].first_token_ms)} · total {ms(test[ch].total_ms)}</span> : <span className="bad">{test[ch].error}</span>)}
              </div>
              <div className="muted small">Test makes one short call to the provider{sel.provider === "stub" ? " (the stub is local and free)" : " and is billed"}.</div>
            </section>
          );
        })}
      </div>
      <section className="panel">
        <h2>Reasoning tasks</h2>
        {data.reasoning
          ? <div className="line"><b>{data.reasoning.provider}/{data.reasoning.model}</b> · effort {data.reasoning.effort} · conversation insights after a chat or call ends</div>
          : <div className="muted">No reasoning model configured (set DEEPSEEK_API_KEY): insights are derived by rule.</div>}
      </section>
      <section className="panel">
        <h2>Providers offered on this server</h2>
        {offered.map((p) => <div key={p.provider} className="line"><b>{p.label}</b> · {p.models.join(", ")}</div>)}
        <div className="muted small">Conversation turns run on OpenAI gpt-4o-mini (OPENAI_API_KEY); reasoning tasks on DeepSeek (DEEPSEEK_API_KEY). Keys stay in the server environment.</div>
      </section>
    </Page>
  );
}
