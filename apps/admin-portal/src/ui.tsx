import { ReactNode, useCallback, useEffect, useState } from "react";
import { post } from "./api";

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(() => {
    setLoading(true);
    fn().then((d) => { setData(d); setError(null); }).catch((e) => setError(String(e.message ?? e))).finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload };
}

export const Badge = ({ tone = "grey", children }: { tone?: string; children: ReactNode }) => <span className={`badge ${tone}`}>{children}</span>;

export function Page({ title, sub, actions, children }: { title: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="page">
      <div className="page-head">
        <div><h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>
        <div className="actions">{actions}</div>
      </div>
      {children}
    </div>
  );
}

export function State({ loading, error }: { loading: boolean; error: string | null }) {
  if (error) return <div className="alert">{error}</div>;
  if (loading) return <div className="muted pad">Loading…</div>;
  return null;
}

export const STATUS_TONE: Record<string, string> = {
  new: "blue", assigned: "blue", in_progress: "amber", pending_customer: "amber", resolved: "green", closed: "grey",
  ok: "green", error: "red", replayed: "grey", not_found: "amber", denied: "red", invalid: "red", refused: "amber",
  matched: "green", mismatch: "amber", locked: "red", active: "blue", ended: "grey",
  positive: "green", neutral: "grey", negative: "red", escalated: "amber", request_raised: "blue", unresolved: "red", abandoned: "grey",
};

export const PRODUCT: Record<string, string> = { HL: "Home", PL: "Personal", AL: "Auto" };

/** A masked customer field. Clicking it fetches the real value; the backend writes each reveal to the audit log. */
export function Masked({ customerId, field, label, masked }: { customerId: string; field: string; label: string; masked: string | null }) {
  const [value, setValue] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!masked) return <>—</>;
  if (shown && value !== null) {
    return <span className="row">{value}<button className="link" onClick={() => setShown(false)}><span className="small">Hide</span></button></span>;
  }
  return (
    <span className="row">
      <button className="link masked" aria-label={`Show ${label}`} title="Show. Each reveal is written to the audit log." onClick={async () => {
        if (value !== null) { setShown(true); return; }
        try { const r = await post(`/v1/admin/customers/${customerId}/reveal`, { field }); setValue(r.value ?? "—"); setShown(true); setErr(null); }
        catch (e) { setErr((e as Error).message); }
      }}>{masked}<span className="small">Show</span></button>
      {err && <span className="bad small">{err}</span>}
    </span>
  );
}
