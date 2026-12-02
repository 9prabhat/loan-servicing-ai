"""Load test against core-backend with the stub LLM, so it measures our code, not a provider.

    python eval/load/run_load.py --users 20 --duration 60 [--report]

Each virtual user loops: start a conversation, verify with the form, then three turns (next EMI, schedule,
foreclosure). Reports turn latency percentiles, throughput and errors, and the backend's own time per turn
(turn duration minus the time covered by LLM calls and tool calls), read from the stored traces.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
ASKS = ["Show me my full EMI schedule for the home loan.", "How much do I need to close my home loan today?"]
PRIYA = {"identifier": "HL-0042-7781", "date_of_birth": "1989-08-14"}


def pct(v: list[float], p: float) -> float | None:
    v = sorted(v)
    if not v:
        return None
    return v[max(0, min(len(v) - 1, int(round(p / 100 * len(v) + 0.5)) - 1))]


async def turn(c: httpx.AsyncClient, cid: str, h: dict, text: str = "", event: str | None = None) -> dict:
    t0 = time.perf_counter()
    r = await c.post("/v1/agent/turns", headers=h, json={"conversation_id": cid, "text": text, "channel": "chat"} | ({"event": event} if event else {}))
    wall = (time.perf_counter() - t0) * 1000
    if r.status_code != 200 or "event: error" in r.text:
        raise RuntimeError(f"turn failed {r.status_code}")
    done = json.loads(r.text.split("event: done\ndata: ")[1].split("\n")[0])
    trace = json.loads(r.text.split("event: turn\ndata: ")[1].split("\n")[0])["trace_id"]
    return {"wall_ms": wall, "first_text_ms": done["first_text_ms"], "total_ms": done["total_ms"], "trace_id": trace}


async def user(c: httpx.AsyncClient, stop: float, out: list, errors: list) -> None:
    while time.monotonic() < stop:
        try:
            d = (await c.post("/v1/conversations", json={"workflow": "loan_servicing", "channel": "chat"})).json()
            cid, h = d["conversation_id"], {"Authorization": f"Bearer {d['token']}"}
            await turn(c, cid, h, "When is my next EMI on the home loan?")
            v = await c.post(f"/v1/conversations/{cid}/verify", headers=h, json=PRIYA)
            if v.json().get("status") != "matched":
                raise RuntimeError("verify failed")
            out.append(await turn(c, cid, h, event="verified"))
            for q in random.sample(ASKS, len(ASKS)):
                out.append(await turn(c, cid, h, q))
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))


def covered(intervals: list[tuple[float, float]]) -> float:
    total, end = 0.0, -1.0
    for a, b in sorted(intervals):
        if b <= end:
            continue
        total += b - max(a, end)
        end = b
    return total


async def overhead(c: httpx.AsyncClient, traces: list[str]) -> list[float]:
    login = await c.post("/v1/admin/login", json={"username": os.environ.get("ADMIN_USERNAME", "admin"),
                                                  "password": os.environ.get("ADMIN_PASSWORD", "admin123")})
    h = {"Authorization": f"Bearer {login.json()['token']}"}
    out = []
    for t in traces:
        r = await c.get(f"/v1/admin/traces/{t}", headers=h)
        if r.status_code != 200:
            continue
        spans = r.json()["spans"]
        turn_span = next((s for s in spans if s["name"] == "agent.turn"), None)
        if not turn_span:
            continue
        external = [(s["offset_ms"], s["offset_ms"] + s["duration_ms"]) for s in spans
                    if s["name"] == "llm.call" or s["name"].startswith("mock-enterprise ") or s["name"] == "smtp send"]
        out.append(turn_span["duration_ms"] - covered(external))
    return out


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    out, errors = [], []
    limits = httpx.Limits(max_connections=a.users * 2, max_keepalive_connections=a.users * 2)
    async with httpx.AsyncClient(base_url=a.base, timeout=30, limits=limits) as c:
        t0 = time.monotonic()
        await asyncio.gather(*(user(c, t0 + a.duration, out, errors) for _ in range(a.users)))
        elapsed = time.monotonic() - t0
        await asyncio.sleep(1.0)       # let the span writer flush
        sample = random.sample([x["trace_id"] for x in out], min(150, len(out)))
        own = await overhead(c, sample)
    f, w, t = [x["first_text_ms"] for x in out], [x["wall_ms"] for x in out], [x["total_ms"] for x in out]
    md = "\n".join([
        f"Run {datetime.now(UTC):%Y-%m-%d %H:%M UTC}: {a.users} virtual users for {a.duration} s against `{a.base}`, stub LLM, "
        "mock-enterprise injecting 50–120 ms per call.", "",
        "| Metric | p50 | p95 | p99 |", "|---|---|---|---|",
        f"| First gated sentence (server) | {pct(f, 50)} ms | {pct(f, 95)} ms | {pct(f, 99)} ms |",
        f"| Whole turn (client wall clock) | {pct(w, 50):.0f} ms | {pct(w, 95):.0f} ms | {pct(w, 99):.0f} ms |",
        f"| Backend's own time per turn (excl. LLM and integrations) | {pct(own, 50):.1f} ms | {pct(own, 95):.1f} ms | {pct(own, 99):.1f} ms |",
        "", f"Turns: **{len(out)}** ({len(out) / elapsed:.1f} per second). Errors: **{len(errors)}**. "
            f"Backend time sampled from {len(own)} stored traces."])
    print(md)
    if errors:
        print("first errors:", errors[:3])
    res = ROOT / "eval/results" / f"load-{datetime.now(UTC):%Y%m%dT%H%M%S}.json"
    res.write_text(json.dumps({"users": a.users, "duration": a.duration, "turns": out, "errors": errors, "own_ms": own}, indent=1))
    if a.report:
        rep = ROOT / "docs/performance-report.md"
        s = rep.read_text()
        start, end = "<!-- load:start -->", "<!-- load:end -->"
        if start in s and end in s:
            rep.write_text(s.split(start)[0] + start + "\n" + md + "\n" + end + s.split(end, 1)[1])
            print("Updated docs/performance-report.md")


if __name__ == "__main__":
    asyncio.run(main())
