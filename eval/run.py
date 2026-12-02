"""Golden journeys: accuracy, grounding and latency against a running core-backend.

    python eval/run.py                      # all journeys, chat and voice, against http://localhost:8000
    python eval/run.py --only j03 --channel chat
    python eval/run.py --seed --report      # reseed mock-enterprise first; write docs/performance-report.md

Each journey is YAML (eval/journeys). Checks: expected tools in order, expected card, every expected figure
present (amounts may be rounded to the rupee; dates by day and month), expected text, zero gate refusals.
Latency is the backend's first gated sentence and whole turn, from the `done` event. On the voice channel this
is the backend part only; audio timings come from the voice service's per-turn metrics.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services/core-backend/src"))
from core_backend.runtime.gate import find_amounts, find_dates  # noqa: E402

PERSONAS = {
    "priya": {"identifier": "HL-0042-7781", "date_of_birth": "1989-08-14",
              "spoken": "My loan number is HL 0042 7781 and my date of birth is 14 August 1989."},
    "rahul": {"identifier": "9987051247", "date_of_birth": "1992-02-03",
              "spoken": "My mobile is 99870 51247 and my date of birth is 3 February 1992."},
}


def lockme() -> dict:
    ident = f"PL-0000-{random.randint(1000, 9999)}"      # unknown identifier: same generic reply, same lock
    return {"identifier": ident, "date_of_birth": "1990-01-01", "spoken": ""}


def parse_sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        ev, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if ev:
            out.append((ev, data or {}))
    return out


def figure_present(fig: str, text: str) -> bool:
    amounts = find_amounts(fig)
    if amounts:
        want = amounts[0]
        return any(a == want or a == want.quantize(1) or a.quantize(1) == want.quantize(1) for a in find_amounts(text))
    dates = find_dates(fig)
    if dates:
        d, m, _ = dates[0]
        return any(x[0] == d and x[1] == m for x in find_dates(text))
    return fig in text


class Run:
    def __init__(self, client: httpx.AsyncClient, journey: dict, channel: str):
        self.c, self.j, self.channel = client, journey, channel
        self.persona = lockme() if journey["persona"] == "lockme" else PERSONAS[journey["persona"]]
        self.failures: list[str] = []
        self.turns: list[dict] = []

    async def turn(self, text: str = "", event: str | None = None) -> list[tuple[str, dict]]:
        t0 = time.perf_counter()
        body = {"conversation_id": self.cid, "text": text, "channel": self.channel} | ({"event": event} if event else {})
        first = None
        events: list[tuple[str, dict]] = []
        async with self.c.stream("POST", "/v1/agent/turns", json=body, headers=self.h) as r:
            r.raise_for_status()
            buf = ""
            async for chunk in r.aiter_text():
                buf += chunk
                while "\n\n" in buf:
                    block, buf = buf.split("\n\n", 1)
                    evs = parse_sse(block)
                    if evs and evs[0][0] == "text" and first is None:
                        first = int((time.perf_counter() - t0) * 1000)
                    events += evs
        done = next((d for e, d in events if e == "done"), {})
        self.turns.append({"channel": self.channel, "tools": [d["tool"] for e, d in events if e == "tool_started"],
                           "first_text_ms": done.get("first_text_ms"), "total_ms": done.get("total_ms"),
                           "client_first_text_ms": first, "gate_refusals": done.get("gate_refusals", 0)})
        return events

    def check(self, i: int, step: dict, events: list[tuple[str, dict]]) -> None:
        tag = f"step {i + 1}"
        text = " ".join(d["text"] for e, d in events if e == "text")
        tools = [d["tool"] for e, d in events if e == "tool_started"]
        cards = [d["kind"] for e, d in events if e == "card"]
        done = next((d for e, d in events if e == "done"), {})
        if any(e == "error" for e, _ in events):
            self.failures.append(f"{tag}: turn error")
        if done.get("gate_refusals"):
            self.failures.append(f"{tag}: {done['gate_refusals']} gate refusal(s)")
        if "expect_tools" in step:
            want = [t for t in step["expect_tools"] if t != "verify_identity"]
            seq = iter([t for t in tools if t != "verify_identity"])
            if want and not all(t in seq for t in want):
                self.failures.append(f"{tag}: tools {tools}, expected {want}")
            if not want and [t for t in tools if t != "verify_identity"]:
                self.failures.append(f"{tag}: expected no account tools, got {tools}")
        if step.get("expect_card") and step["expect_card"] not in cards:
            self.failures.append(f"{tag}: no {step['expect_card']} card (got {cards})")
        for fig in step.get("expect_figures", []):
            if not figure_present(fig, text):
                self.failures.append(f"{tag}: figure {fig} missing from reply")
        for s in step.get("expect_text", []):
            if s.lower() not in text.lower():
                self.failures.append(f"{tag}: '{s}' missing from reply")
        for s in step.get("expect_absent", []):
            if s.lower() in text.lower():
                self.failures.append(f"{tag}: '{s}' must not appear")
        if step.get("expect_no_figures") and find_amounts(text):
            self.failures.append(f"{tag}: reply contains amounts {find_amounts(text)}")

    async def go(self) -> dict:
        r = await self.c.post("/v1/conversations", json={"workflow": self.j["workflow"], "channel": self.channel})
        r.raise_for_status()
        d = r.json()
        self.cid, self.h = d["conversation_id"], {"Authorization": f"Bearer {d['token']}"}
        if self.channel == "voice":
            await self.turn(event="call_started")
        for i, step in enumerate(self.j["steps"]):
            if "say" in step:
                self.check(i, step, await self.turn(step["say"]))
            elif "verify" in step:
                details = dict(self.persona)
                if step["verify"] == "wrong":
                    details["date_of_birth"] = "1990-01-01"
                if self.channel == "voice" and step["verify"] is True:
                    self.check(i, step, await self.turn(details["spoken"]))
                    continue
                v = await self.c.post(f"/v1/conversations/{self.cid}/verify", headers=self.h,
                                      json={k: details[k] for k in ("identifier", "date_of_birth")})
                status = v.json().get("status")
                if step.get("expect_verify") and status != step["expect_verify"]:
                    self.failures.append(f"step {i + 1}: verify {status}, expected {step['expect_verify']}")
                if status == "matched":
                    self.check(i, step, await self.turn(event="verified"))
        await self.c.post(f"/v1/conversations/{self.cid}/end", headers=self.h, json={"reason": "eval"})
        return {"journey": self.j["id"], "title": self.j["title"], "channel": self.channel, "passed": not self.failures,
                "failures": self.failures, "turns": self.turns, "conversation_id": self.cid}


def pct(values: list[int], p: float) -> int | None:
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = max(0, min(len(v) - 1, int(round(p / 100 * len(v) + 0.5)) - 1))
    return v[k]


def markdown(results: list[dict], meta: dict) -> str:
    lines = [f"Run {meta['at']} against `{meta['base']}`, model `{meta['model']}`, {meta['journeys']} journeys × channels.", "",
             "| Journey | Channel | Result | Notes |", "|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['journey']} {r['title']} | {r['channel']} | {'pass' if r['passed'] else '**fail**'} | "
                     f"{'; '.join(r['failures']) or '—'} |")
    tool_turns = [t for r in results for t in r["turns"] if t["tools"]]
    lines += ["", "Latency of turns that called at least one tool (backend, ms):", "",
              "| Channel | Turns | First text p50 | First text p95 | Whole turn p50 | Whole turn p95 |", "|---|---|---|---|---|---|"]
    for ch in ("chat", "voice"):
        ts = [t for t in tool_turns if t["channel"] == ch]
        if ts:
            f, w = [t["first_text_ms"] for t in ts], [t["total_ms"] for t in ts]
            lines.append(f"| {ch} | {len(ts)} | {pct(f, 50)} | {pct(f, 95)} | {pct(w, 50)} | {pct(w, 95)} |")
    refusals = sum(t["gate_refusals"] or 0 for r in results for t in r["turns"])
    lines += ["", f"Gate refusals across all turns: **{refusals}**. Passed: **{sum(r['passed'] for r in results)} of {len(results)}**."]
    return "\n".join(lines)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--only", help="journey id prefix, e.g. j03")
    ap.add_argument("--channel", choices=["chat", "voice"])
    ap.add_argument("--seed", action="store_true", help="reload mock-enterprise seed data first")
    ap.add_argument("--report", action="store_true", help="write the results into docs/performance-report.md")
    a = ap.parse_args()
    if a.seed:
        import subprocess
        subprocess.run([sys.executable, "-m", "core_backend.seed"], check=True, cwd=ROOT,
                       env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "services/core-backend/src")})
    journeys = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "eval/journeys").glob("*.yaml"))]
    journeys = [j for j in journeys if not a.only or j["id"].startswith(a.only)]
    results = []
    async with httpx.AsyncClient(base_url=a.base, timeout=60) as c:
        for j in journeys:
            for ch in j.get("channels", ["chat", "voice"] if j["persona"] != "lockme" else ["chat"]):
                if a.channel and ch != a.channel:
                    continue
                res = await Run(c, j, ch).go()
                results.append(res)
                print(f"{'PASS' if res['passed'] else 'FAIL'}  {j['id']:<28} {ch:<6} {'; '.join(res['failures'])}")
        model = next((t for r in results for t in r["turns"]), None)
        login = await c.post("/v1/admin/login", json={"username": __import__("os").environ.get("ADMIN_USERNAME", "admin"),
                                                       "password": __import__("os").environ.get("ADMIN_PASSWORD", "admin123")})
        model_label = "unknown"
        if login.status_code == 200:
            m = (await c.get("/v1/admin/models", headers={"Authorization": f"Bearer {login.json()['token']}"})).json()
            model_label = ", ".join(f"{ch}: {s['provider']}/{s['model']}" for ch, s in m["selection"].items())
    meta = {"at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), "base": a.base, "model": model_label, "journeys": len(journeys)}
    out = ROOT / "eval/results" / f"eval-{datetime.now(UTC):%Y%m%dT%H%M%S}.json"
    out.write_text(json.dumps({"meta": meta, "results": results}, indent=2))
    md = markdown(results, meta)
    print("\n" + md + f"\n\nSaved {out.relative_to(ROOT)}")
    if a.report:
        rep = ROOT / "docs/performance-report.md"
        s = rep.read_text()
        start, end = "<!-- eval:start -->", "<!-- eval:end -->"
        if start in s and end in s:
            rep.write_text(s.split(start)[0] + start + "\n" + md + "\n" + end + s.split(end, 1)[1])
            print("Updated docs/performance-report.md")
    _ = model
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
