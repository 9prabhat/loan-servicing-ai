import { useState } from "react";
import { Card, Session, pdfHref } from "../api";

const PREVIEW_ROWS = 6;

export function CardView({ card, session }: { card: Card; session: Session }) {
  const [all, setAll] = useState(false);
  const table = card.table;
  const rows = table ? (all ? table.rows : table.rows.slice(0, PREVIEW_ROWS)) : [];
  return (
    <div className={`card card-${card.kind}`}>
      <div className="card-head">
        <div>
          <div className="card-title">{card.title}</div>
          {card.subtitle && <div className="card-sub">{card.subtitle}</div>}
        </div>
        {card.pdf && card.pdf_url && (
          <a className="pdf" href={pdfHref(session, card)} download>
            <span className="pdf-badge">PDF</span> Download
          </a>
        )}
      </div>
      {card.rows.length > 0 && (
        <dl className="kv">
          {card.rows.map(([k, v], i) => (
            <div key={i} className={/^total/i.test(k) ? "kv-row total" : "kv-row"}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {table && table.rows.length > 0 && (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead>
              <tr>{table.columns.map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>{r.map((v, j) => <td key={j} className={String(v) === "overdue" ? "bad" : ""}>{v}</td>)}</tr>
              ))}
            </tbody>
          </table>
          {table.rows.length > PREVIEW_ROWS && (
            <button className="link" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${table.rows.length} rows`}
            </button>
          )}
        </div>
      )}
      {card.note && <p className="card-note">{card.note}</p>}
      {card.actions.map((a) => (
        <a key={a.url} className="btn btn-primary btn-block" href={a.url} target="_blank" rel="noreferrer">{a.label}</a>
      ))}
    </div>
  );
}
