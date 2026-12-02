import { api, when } from "../api";
import { Page, State, useLoad } from "../ui";

export function Audit() {
  const { data, error, loading } = useLoad(() => api("/v1/admin/audit?limit=200"));
  return (
    <Page title="Audit log" sub="Admin changes and every action the agent took (requests, payment links, promises, emails).">
      <State loading={loading && !data} error={error} />
      {data && (
        <table className="grid">
          <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
          <tbody>{data.items.map((a: any, i: number) => (
            <tr key={i}><td>{when(a.at)}</td><td>{a.actor}</td><td className="mono">{a.action}</td><td className="mono">{a.target ?? "—"}</td>
              <td className="clip mono small">{a.detail ? JSON.stringify(a.detail) : ""}</td></tr>))}
          </tbody>
        </table>
      )}
    </Page>
  );
}
