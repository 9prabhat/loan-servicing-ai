import { FormEvent, useEffect, useState } from "react";
import { post, token } from "./api";
import { Audit } from "./pages/Audit";
import { ConversationDetail, Conversations } from "./pages/Conversations";
import { CustomerDetail, Customers } from "./pages/Customers";
import { AddLoan, LoanDetail, Loans } from "./pages/Loans";
import { Models } from "./pages/Models";
import { Performance, Trace } from "./pages/Performance";
import { Requests } from "./pages/Requests";

const NAV = [
  ["conversations", "Conversations"], ["requests", "Service requests"], ["customers", "Customers"], ["loans", "Loans"],
  ["performance", "Performance"], ["models", "AI model"], ["audit", "Audit log"],
] as const;

function useRoute() {
  const [hash, setHash] = useState(location.hash || "#/conversations");
  useEffect(() => {
    const on = () => setHash(location.hash || "#/conversations");
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return hash.replace(/^#\//, "").split("/");
}

function Login() {
  const [u, setU] = useState("admin");
  const [p, setP] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await post<{ token: string }>("/v1/admin/login", { username: u, password: p });
      token.set(r.token);
      location.hash = "#/conversations";
    } catch (x) { setErr((x as Error).message); }
  }
  return (
    <div className="login">
      <form onSubmit={submit} className="panel login-box">
        <div className="brand"><span className="logo">L</span> Lumen Ops</div>
        <label className="field"><span>Username</span><input className="input" value={u} onChange={(e) => setU(e.target.value)} /></label>
        <label className="field"><span>Password</span><input className="input" type="password" value={p} autoFocus onChange={(e) => setP(e.target.value)} /></label>
        {err && <div className="alert">{err}</div>}
        <button className="btn primary">Sign in</button>
      </form>
    </div>
  );
}

export default function App() {
  const [section, id, sub] = useRoute();
  if (!token.get() || section === "login") return <Login />;
  let page;
  switch (section) {
    case "conversations": page = id ? <ConversationDetail id={id} /> : <Conversations />; break;
    case "requests": page = <Requests />; break;
    case "customers": page = id ? <CustomerDetail id={id} /> : <Customers />; break;
    case "loans": page = id === "new" ? <AddLoan /> : id ? <LoanDetail id={id} /> : <Loans />; break;
    case "performance": page = <Performance />; break;
    case "traces": page = <Trace id={id} />; break;
    case "models": page = <Models />; break;
    case "audit": page = <Audit />; break;
    default: page = <Conversations />;
  }
  void sub;
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><span className="logo">L</span> Lumen Ops</div>
        <nav>{NAV.map(([k, label]) => <a key={k} href={`#/${k}`} className={section === k || (k === "performance" && section === "traces") ? "on" : ""}>{label}</a>)}</nav>
        <button className="link signout" onClick={() => { token.set(null); location.hash = "#/login"; }}>Sign out</button>
      </aside>
      <main className="main">{page}</main>
    </div>
  );
}
