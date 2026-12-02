import { useState } from "react";
import { api, inr, when } from "../api";
import { Badge, Masked, Page, PRODUCT, State, STATUS_TONE, useLoad } from "../ui";

export function Customers() {
  const [q, setQ] = useState("");
  const { data, error, loading } = useLoad(() => api(`/v1/admin/customers?limit=200${q ? `&q=${encodeURIComponent(q)}` : ""}`), [q]);
  return (
    <Page title="Customers" sub="Borrowers in the mock LMS. Mobile and email are masked; open a customer to see their loans."
          actions={<input className="input" style={{ width: 300 }} placeholder="Search name, mobile, email or ID" value={q} onChange={(e) => setQ(e.target.value)} />}>
      <State loading={loading && !data} error={error} />
      {data && (
        <table className="grid">
          <thead><tr><th>Customer</th><th>Name</th><th>Mobile</th><th>Email</th><th>City</th><th className="num">Loans</th></tr></thead>
          <tbody>{data.items.map((c: any) => (
            <tr key={c.customer_id} className="click" onClick={() => (location.hash = `#/customers/${c.customer_id}`)}>
              <td className="mono">{c.customer_id}</td><td>{c.name}</td><td className="mono">{c.mobile_masked}</td>
              <td>{c.email ?? "—"}</td><td>{c.city ?? "—"}</td><td className="num">{c.loan_count}</td>
            </tr>))}
          </tbody>
        </table>
      )}
      {data && <div className="muted small pad">{data.total} customers</div>}
    </Page>
  );
}

export function CustomerDetail({ id }: { id: string }) {
  const { data: c, error, loading } = useLoad(() => api(`/v1/admin/customers/${id}`), [id]);
  const convos = useLoad(() => api(`/v1/admin/conversations?customer_id=${encodeURIComponent(id)}&limit=20`), [id]);
  if (!c) return <Page title={id} actions={<a className="btn" href="#/customers">Back</a>}><State loading={loading} error={error} /></Page>;
  const t = c.totals;
  return (
    <Page title={c.name} sub={<>{c.customer_id} · {c.city ?? "no city on file"} · {c.loans.length} {c.loans.length === 1 ? "loan" : "loans"}</>}
          actions={<a className="btn" href="#/customers">Back</a>}>
      <div className="tiles">
        <div className="tile"><span>Principal outstanding</span><b>{inr(t.principal_outstanding, 2)}</b></div>
        <div className="tile"><span>Monthly EMIs</span><b>{inr(t.monthly_emi)}</b></div>
        <div className={`tile ${t.overdue_count ? "warn" : ""}`}><span>Overdue</span><b>{t.overdue_count ? `${inr(t.overdue_amount)} (${t.overdue_count})` : "None"}</b></div>
        <div className="tile"><span>Open requests</span><b>{t.open_requests ?? "—"}</b></div>
      </div>
      <div className="cols">
        <div className="stack">
          <section className="panel">
            <h2>Loans</h2>
            {c.loans.length ? (
              <table className="grid compact">
                <thead><tr><th>Loan</th><th>Product</th><th className="num">Outstanding</th><th className="num">EMI</th><th>Next due</th><th>Overdue</th><th>Status</th></tr></thead>
                <tbody>{c.loans.map((l: any) => (
                  <tr key={l.loan_id} className="click" onClick={() => (location.hash = `#/loans/${l.loan_id}`)}>
                    <td><a className="mono" href={`#/loans/${l.loan_id}`}>{l.loan_id}</a></td>
                    <td>{PRODUCT[l.product]} · {l.annual_rate}% {l.rate_type}</td>
                    <td className="num">{inr(l.position.principal_outstanding, 2)}</td><td className="num">{inr(l.emi)}</td>
                    <td>{l.position.next_due_date ?? "—"}</td>
                    <td className={l.position.overdue_count ? "bad" : ""}>{l.position.overdue_count ? `${inr(l.position.overdue_amount)} (${l.position.overdue_count})` : "None"}</td>
                    <td><Badge tone={l.status === "active" ? "blue" : "grey"}>{l.status}</Badge></td>
                  </tr>))}
                </tbody>
              </table>
            ) : <p className="muted">No loans. <a href="#/loans/new">Add a loan</a></p>}
          </section>
          <section className="panel">
            <h2>Conversations{convos.data && convos.data.total > convos.data.items.length
              ? <span className="muted small"> · latest {convos.data.items.length} of {convos.data.total.toLocaleString("en-IN")}</span> : null}</h2>
            {convos.error ? <div className="alert">{convos.error}</div> : !convos.data ? <p className="muted">Loading…</p>
              : convos.data.items.length ? (
                <table className="grid compact">
                  <thead><tr><th>Started</th><th>Workflow</th><th>Channel</th><th>Outcome</th><th>Summary</th></tr></thead>
                  <tbody>{convos.data.items.map((x: any) => (
                    <tr key={x.conversation_id} className="click" onClick={() => (location.hash = `#/conversations/${x.conversation_id}`)}>
                      <td>{when(x.started_at)}</td><td>{x.workflow === "collections" ? "Collections" : "Servicing"}</td>
                      <td><Badge tone={x.channel === "voice" ? "violet" : "grey"}>{x.channel}</Badge></td>
                      <td>{x.resolution ? <Badge tone={STATUS_TONE[x.resolution]}>{x.resolution.replace("_", " ")}</Badge> : <span className="muted">{x.status}</span>}</td>
                      <td className="clip">{x.summary ?? ""}</td>
                    </tr>))}
                  </tbody>
                </table>
              ) : <p className="muted">None yet. A conversation shows here once the customer passes the identity check.</p>}
          </section>
        </div>
        <div className="stack">
          <section className="panel">
            <h2>Profile</h2>
            <dl className="kv">
              <dt>Name</dt><dd>{c.name}</dd>
              <dt>Customer ID</dt><dd className="mono">{c.customer_id}</dd>
              <dt>Mobile</dt><dd><Masked customerId={c.customer_id} field="mobile" label="mobile number" masked={c.mobile} /></dd>
              <dt>Email</dt><dd><Masked customerId={c.customer_id} field="email" label="email" masked={c.email} /></dd>
              <dt>City</dt><dd>{c.city ?? "—"}</dd>
              <dt>Date of birth</dt><dd><Masked customerId={c.customer_id} field="dob" label="date of birth" masked={c.dob} /></dd>
              <dt>Father's name</dt><dd><Masked customerId={c.customer_id} field="father_name" label="father's name" masked={c.father_name} /></dd>
            </dl>
            <div className="muted small">Date of birth is what the customer gives to pass the identity check. Each reveal is written to the audit log.</div>
          </section>
          <section className="panel">
            <h2>Service requests</h2>
            {c.service_requests === null ? <p className="muted">The CRM is unavailable. Reload to try again.</p>
              : c.service_requests.length ? c.service_requests.map((r: any) => (
                <div key={r.sr_id} className="line"><span className="mono">{r.sr_id}</span> · {r.category.replaceAll("_", " ")}
                  {r.loan_id && <> · <a className="mono" href={`#/loans/${r.loan_id}`}>{r.loan_id}</a></>} · <Badge tone={STATUS_TONE[r.status]}>{r.status.replace("_", " ")}</Badge> · raised {when(r.created_at)}</div>))
              : <p className="muted">None</p>}
          </section>
          <section className="panel">
            <h2>Promises to pay</h2>
            {c.promises_to_pay === null ? <p className="muted">The CRM is unavailable. Reload to try again.</p>
              : c.promises_to_pay.length ? c.promises_to_pay.map((x: any) => (
                <div key={x.id} className="line">{x.ptp_date} · {inr(x.amount, 2)} · <a className="mono" href={`#/loans/${x.loan_id}`}>{x.loan_id}</a> · <Badge tone={x.status === "open" ? "amber" : "grey"}>{x.status}</Badge>{x.delay_reason ? ` · ${x.delay_reason}` : ""}</div>))
              : <p className="muted">None</p>}
          </section>
        </div>
      </div>
    </Page>
  );
}
