import { Fragment, useEffect, useState } from "react";
import { api, inr, post, when } from "../api";
import { Badge, Masked, Page, PRODUCT, State, STATUS_TONE, useLoad } from "../ui";

export function Loans() {
  const [q, setQ] = useState("");
  const { data, error, loading } = useLoad(() => api(`/v1/admin/loans?limit=200${q ? `&q=${encodeURIComponent(q)}` : ""}`), [q]);
  const [csv, setCsv] = useState<string | null>(null);
  const [res, setRes] = useState<any>(null);
  return (
    <Page title="Loans" sub="The mock LMS. A loan saved here is answerable in chat straight away."
          actions={<><input className="input" placeholder="Search loan number" value={q} onChange={(e) => setQ(e.target.value)} />
            <button className="btn" onClick={() => setCsv(csv === null ? "" : null)}>Import CSV</button>
            <a className="btn primary" href="#/loans/new">Add loan</a></>}>
      {csv !== null && (
        <div className="panel stack-sm">
          <div className="muted small">Columns: customer_id, product, purpose, principal, annual_rate, rate_type, tenure_months, disbursed_on, first_due_date, loan_id (optional)</div>
          <textarea className="input mono" rows={5} value={csv} onChange={(e) => setCsv(e.target.value)} placeholder="customer_id,product,purpose,principal,..." />
          <div className="row"><button className="btn primary" onClick={async () => setRes(await api("/v1/admin/loans/import", { method: "POST", body: csv, headers: { "Content-Type": "text/csv" } }))}>Import</button>
            {res && <span>{res.created.length} created · {res.errors.length} errors {res.errors.map((e: any) => <div key={e.row} className="bad small">Row {e.row}: {e.error}</div>)}</span>}</div>
        </div>
      )}
      <State loading={loading && !data} error={error} />
      {data && (
        <table className="grid">
          <thead><tr><th>Loan</th><th>Customer</th><th>Product</th><th className="num">Principal</th><th className="num">Rate</th><th className="num">EMI</th><th>Tenure</th><th>Disbursed</th><th>Status</th></tr></thead>
          <tbody>{data.items.map((l: any) => (
            <tr key={l.loan_id} className="click" onClick={() => (location.hash = `#/loans/${l.loan_id}`)}>
              <td className="mono">{l.loan_id}</td><td><a className="mono" href={`#/customers/${l.customer_id}`} onClick={(e) => e.stopPropagation()}>{l.customer_id}</a></td><td>{PRODUCT[l.product]} · {l.purpose}</td>
              <td className="num">{inr(l.principal)}</td><td className="num">{l.annual_rate}% {l.rate_type}</td><td className="num">{inr(l.emi)}</td>
              <td>{l.tenure_months} mo</td><td>{l.disbursed_on}</td><td><Badge tone={STATUS_TONE[l.status]}>{l.status}</Badge></td>
            </tr>))}
          </tbody>
        </table>
      )}
      {data && <div className="muted small pad">{data.total} loans</div>}
    </Page>
  );
}

export function LoanDetail({ id }: { id: string }) {
  const { data: l, error, loading, reload } = useLoad(() => api(`/v1/admin/loans/${id}`), [id]);
  const [pay, setPay] = useState({ paid_on: new Date().toISOString().slice(0, 10), amount: "", mode: "NEFT" });
  const [msg, setMsg] = useState<string | null>(null);
  if (!l) return <Page title={id}><State loading={loading} error={error} /></Page>;
  const p = l.position, t = l.terms, q = l.closure, c = l.customer;
  return (
    <Page title={`${PRODUCT[l.product]} loan ${l.loan_id}`} sub={<><a href={`#/customers/${c.customer_id}`}>{c.name} ({c.customer_id})</a> · {l.annual_rate}% {l.rate_type} · {l.purpose} use · disbursed {l.disbursed_on}</>}
          actions={<a className="btn" href="#/loans">Back</a>}>
      <div className="tiles">
        <div className="tile"><span>Principal outstanding</span><b>{inr(p.principal_outstanding, 2)}</b></div>
        <div className="tile"><span>EMI</span><b>{inr(l.emi)}</b></div>
        <div className="tile"><span>Next due</span><b>{p.next_due_date ?? "—"}</b></div>
        <div className="tile"><span>EMIs left</span><b>{p.emis_left} of {l.tenure_months}</b></div>
        <div className={`tile ${p.overdue_count ? "warn" : ""}`}><span>Overdue</span><b>{p.overdue_count ? `${inr(p.overdue_amount)} (${p.overdue_count})` : "None"}</b></div>
        <div className="tile"><span>To close today</span><b>{inr(q.total, 2)}</b></div>
      </div>
      <div className="trio">
        <section className="panel">
          <h2>Loan details</h2>
          <dl className="kv">
            <dt>Status</dt><dd><Badge tone={l.status === "active" ? "blue" : "grey"}>{l.status}</Badge></dd>
            <dt>Product</dt><dd>{PRODUCT[l.product]} loan · {l.purpose} use</dd>
            <dt>Loan amount</dt><dd>{inr(l.principal, 2)}</dd>
            <dt>Rate</dt><dd>{l.annual_rate}% {l.rate_type}</dd>
            <dt>Tenure</dt><dd>{l.tenure_months} months</dd>
            <dt>Disbursed</dt><dd>{l.disbursed_on}</dd>
            <dt>First EMI</dt><dd>{l.first_due_date}</dd>
            <dt>Last EMI</dt><dd>{t.last_due_date ?? "—"}</dd>
            <dt>Total interest</dt><dd>{inr(t.total_interest, 2)}</dd>
            <dt>Total payable</dt><dd>{inr(t.total_payable, 2)}</dd>
          </dl>
        </section>
        <section className="panel">
          <h2>Customer</h2>
          <dl className="kv">
            <dt>Name</dt><dd><a href={`#/customers/${c.customer_id}`}>{c.name}</a></dd>
            <dt>Customer ID</dt><dd className="mono">{c.customer_id}</dd>
            <dt>Mobile</dt><dd><Masked customerId={c.customer_id} field="mobile" label="mobile number" masked={c.mobile} /></dd>
            <dt>Email</dt><dd><Masked customerId={c.customer_id} field="email" label="email" masked={c.email} /></dd>
            <dt>City</dt><dd>{c.city ?? "—"}</dd>
            <dt>Date of birth</dt><dd><Masked customerId={c.customer_id} field="dob" label="date of birth" masked={c.dob} /></dd>
            <dt>Father's name</dt><dd><Masked customerId={c.customer_id} field="father_name" label="father's name" masked={c.father_name} /></dd>
            <dt>Other loans</dt><dd>{c.other_loans.length ? c.other_loans.map((o: any) => (
              <div key={o.loan_id}><a className="mono" href={`#/loans/${o.loan_id}`}>{o.loan_id}</a> · {PRODUCT[o.product]} · {inr(o.emi)} EMI · {o.status}</div>)) : "None"}</dd>
          </dl>
          <div className="muted small">Date of birth is what the customer gives to pass the identity check. Each reveal is written to the audit log.</div>
        </section>
        <section className="panel">
          <h2>Closure amount today</h2>
          <dl className="kv wide">
            {q.lines.map((x: any) => <Fragment key={x.label}><dt>{x.label}</dt><dd className="num">{inr(x.amount, 2)}</dd></Fragment>)}
            <dt className="total">Total to close</dt><dd className="num total">{inr(q.total, 2)}</dd>
          </dl>
          <div className="muted small">As of {q.as_of}, valid until {q.valid_until}. {q.charge_reason}</div>
        </section>
      </div>
      <div className="cols">
        <section className="panel">
          <h2>Schedule</h2>
          <div className="scroll">
            <table className="grid compact"><thead><tr><th>#</th><th>Due</th><th className="num">EMI</th><th className="num">Principal</th><th className="num">Interest</th><th className="num">Balance</th><th>Status</th></tr></thead>
              <tbody>{l.schedule.map((r: any) => (
                <tr key={r.n}><td>{r.n}</td><td>{r.due_date}</td><td className="num">{inr(r.emi, 2)}</td><td className="num">{inr(r.principal, 2)}</td>
                  <td className="num">{inr(r.interest, 2)}</td><td className="num">{inr(r.closing, 2)}</td>
                  <td><Badge tone={r.status === "paid" ? "green" : r.status === "overdue" ? "red" : "grey"}>{r.status}</Badge></td></tr>))}
              </tbody>
            </table>
          </div>
        </section>
        <section className="stack">
          <div className="panel stack-sm">
            <h2>Record a payment</h2>
            <div className="muted small">Applied to the oldest unpaid instalment when it covers the EMI.</div>
            <input className="input" type="date" value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} />
            <input className="input" placeholder={`Amount, e.g. ${Number(l.emi).toFixed(2)}`} value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} />
            <select className="input" value={pay.mode} onChange={(e) => setPay({ ...pay, mode: e.target.value })}>{["NEFT", "UPI", "IMPS", "NACH", "CASH", "CHEQUE"].map((m) => <option key={m}>{m}</option>)}</select>
            <button className="btn primary" disabled={!pay.amount} onClick={async () => {
              try { const r = await post(`/v1/admin/loans/${id}/payments`, pay); setMsg(r.applied_to_n ? `Applied to EMI ${r.applied_to_n}` : "Recorded as a part payment"); reload(); }
              catch (e) { setMsg((e as Error).message); }
            }}>Record payment</button>
            {msg && <div className="muted">{msg}</div>}
          </div>
          <div className="panel">
            <h2>Payments</h2>
            {l.payments.slice(0, 12).map((x: any) => <div key={x.payment_id} className="line">{x.paid_on} · {inr(x.amount, 2)} · {x.mode} · {x.applied_to_n ? `EMI ${x.applied_to_n}` : "part"}</div>)}
          </div>
          <div className="panel">
            <h2>Charges</h2>
            {l.charges.length ? l.charges.map((c: any) => <div key={c.id} className="line">{c.levied_on} · {c.kind.replace("_", " ")} {inr(c.amount)} + GST {inr(c.gst)} · <Badge tone={c.status === "unpaid" ? "amber" : "grey"}>{c.status}</Badge></div>) : <p className="muted">None</p>}
          </div>
          <div className="panel">
            <h2>Service requests</h2>
            {l.service_requests === null ? <p className="muted">The CRM is unavailable. Reload to try again.</p>
              : l.service_requests.length ? l.service_requests.map((r: any) => (
                <div key={r.sr_id} className="line"><span className="mono">{r.sr_id}</span> · {r.category.replaceAll("_", " ")} · <Badge tone={STATUS_TONE[r.status]}>{r.status.replace("_", " ")}</Badge> · raised {when(r.created_at)}</div>))
              : <p className="muted">None</p>}
          </div>
          <div className="panel">
            <h2>Promises to pay</h2>
            {l.promises_to_pay === null ? <p className="muted">The CRM is unavailable. Reload to try again.</p>
              : l.promises_to_pay.length ? l.promises_to_pay.map((x: any) => (
                <div key={x.id} className="line">{x.ptp_date} · {inr(x.amount, 2)} · <Badge tone={x.status === "open" ? "amber" : "grey"}>{x.status}</Badge>{x.delay_reason ? ` · ${x.delay_reason}` : ""}</div>))
              : <p className="muted">None</p>}
          </div>
        </section>
      </div>
    </Page>
  );
}

export function AddLoan() {
  const today = new Date().toISOString().slice(0, 10);
  const [f, setF] = useState({ customer_id: "", loan_id: "", product: "HL", purpose: "personal", principal: "2500000", annual_rate: "8.75",
                                rate_type: "floating", tenure_months: "240", disbursed_on: today, first_due_date: "" });
  const [preview, setPreview] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const customers = useLoad(() => api("/v1/admin/customers?limit=100"));
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });

  useEffect(() => {
    if (!f.principal || !f.annual_rate || !f.tenure_months || !f.first_due_date) { setPreview(null); return; }
    const t = setTimeout(() => {
      api(`/v1/admin/loans/preview?principal=${f.principal}&annual_rate=${f.annual_rate}&tenure_months=${f.tenure_months}&first_due_date=${f.first_due_date}`)
        .then(setPreview).catch(() => setPreview(null));
    }, 250);
    return () => clearTimeout(t);
  }, [f.principal, f.annual_rate, f.tenure_months, f.first_due_date]);

  async function save() {
    try {
      const body: any = { ...f, tenure_months: Number(f.tenure_months) };
      if (!body.loan_id) delete body.loan_id;
      const r = await post("/v1/admin/loans", body);
      location.hash = `#/loans/${r.loan_id}`;
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <Page title="Add loan" sub="The EMI schedule is generated on save with the same finance code the agent uses." actions={<a className="btn" href="#/loans">Cancel</a>}>
      <div className="cols">
        <section className="panel form">
          <label className="field"><span>Customer</span>
            <select className="input" value={f.customer_id} onChange={set("customer_id")}>
              <option value="">Choose…</option>{customers.data?.items.map((c: any) => <option key={c.customer_id} value={c.customer_id}>{c.customer_id} · {c.name} · {c.mobile_masked}</option>)}
            </select></label>
          <div className="row2">
            <label className="field"><span>Product</span><select className="input" value={f.product} onChange={set("product")}><option value="HL">Home</option><option value="PL">Personal</option><option value="AL">Auto</option></select></label>
            <label className="field"><span>Loan number (optional)</span><input className="input mono" placeholder={`${f.product}-0000-0000`} value={f.loan_id} onChange={set("loan_id")} /></label>
          </div>
          <div className="row2">
            <label className="field"><span>Principal (₹)</span><input className="input" value={f.principal} onChange={set("principal")} /></label>
            <label className="field"><span>Annual rate (%)</span><input className="input" value={f.annual_rate} onChange={set("annual_rate")} /></label>
          </div>
          <div className="row2">
            <label className="field"><span>Rate type</span><select className="input" value={f.rate_type} onChange={set("rate_type")}><option value="floating">Floating</option><option value="fixed">Fixed</option></select></label>
            <label className="field"><span>Purpose</span><select className="input" value={f.purpose} onChange={set("purpose")}><option value="personal">Personal</option><option value="business">Business</option></select></label>
          </div>
          <div className="row2">
            <label className="field"><span>Tenure (months)</span><input className="input" value={f.tenure_months} onChange={set("tenure_months")} /></label>
            <label className="field"><span>Disbursed on</span><input className="input" type="date" value={f.disbursed_on} onChange={set("disbursed_on")} /></label>
          </div>
          <label className="field"><span>First EMI date</span><input className="input" type="date" value={f.first_due_date} onChange={set("first_due_date")} /></label>
          {err && <div className="alert">{err}</div>}
          <button className="btn primary" disabled={!f.customer_id || !preview} onClick={save}>Save loan</button>
        </section>
        <section className="panel">
          <h2>Preview</h2>
          {preview ? (
            <>
              <div className="tiles">
                <div className="tile"><span>EMI</span><b>{inr(preview.emi)}</b></div>
                <div className="tile"><span>Total interest</span><b>{inr(preview.total_interest)}</b></div>
                <div className="tile"><span>Last EMI</span><b>{preview.last_due_date}</b></div>
              </div>
              <table className="grid compact"><thead><tr><th>#</th><th>Due</th><th className="num">Principal</th><th className="num">Interest</th><th className="num">Balance</th></tr></thead>
                <tbody>{preview.instalments.map((r: any) => <tr key={r.n}><td>{r.n}</td><td>{r.due_date}</td><td className="num">{inr(r.principal, 2)}</td><td className="num">{inr(r.interest, 2)}</td><td className="num">{inr(r.closing, 2)}</td></tr>)}</tbody>
              </table>
              <div className="muted small">{f.rate_type === "floating" && f.purpose === "personal" ? "No foreclosure charge will apply (RBI 2025: floating rate, individual, non-business)." : "Foreclosure charge applies per the product policy, plus 18% GST."}</div>
            </>
          ) : <p className="muted">Enter principal, rate, tenure and first EMI date.</p>}
          <div className="muted small">Updated {when(new Date().toISOString())}</div>
        </section>
      </div>
    </Page>
  );
}
