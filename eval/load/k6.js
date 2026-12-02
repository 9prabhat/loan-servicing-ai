// k6 version of the load test (for machines with k6): k6 run -e BASE=http://localhost:8000 eval/load/k6.js
import http from "k6/http";
import { check } from "k6";
import { Trend } from "k6/metrics";

const firstText = new Trend("turn_first_text_ms", true);
const BASE = __ENV.BASE || "http://localhost:8000";
export const options = { vus: 20, duration: "60s", thresholds: { http_req_failed: ["rate<0.01"], turn_first_text_ms: ["p(95)<1500"] } };

function turn(cid, h, body) {
  const r = http.post(`${BASE}/v1/agent/turns`, JSON.stringify({ conversation_id: cid, channel: "chat", ...body }), { headers: h });
  check(r, { "turn ok": (x) => x.status === 200 && !x.body.includes("event: error") });
  const m = r.body.match(/event: done\ndata: (.*)\n/);
  if (m) firstText.add(JSON.parse(m[1]).first_text_ms || 0);
}

export default function () {
  const s = http.post(`${BASE}/v1/conversations`, JSON.stringify({ workflow: "loan_servicing", channel: "chat" }), { headers: { "Content-Type": "application/json" } }).json();
  const h = { "Content-Type": "application/json", Authorization: `Bearer ${s.token}` };
  turn(s.conversation_id, h, { text: "When is my next EMI on the home loan?" });
  http.post(`${BASE}/v1/conversations/${s.conversation_id}/verify`, JSON.stringify({ identifier: "HL-0042-7781", date_of_birth: "1989-08-14" }), { headers: h });
  turn(s.conversation_id, h, { event: "verified" });
  turn(s.conversation_id, h, { text: "How much do I need to close my home loan today?" });
}
