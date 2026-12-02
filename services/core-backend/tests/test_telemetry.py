"""B3: a request's spans land in the database; SQL spans are children of the request span; traceparent is honoured."""

import httpx
from fastapi import FastAPI
from sqlalchemy import select, text

from core_backend.database import init_db, make_engine, make_sessionmaker
from core_backend.models import Span
from core_backend.telemetry import SpanWriter, TraceMiddleware, instrument_engine


async def test_request_and_sql_spans_are_written_with_parentage(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    await init_db(engine)
    instrument_engine(engine)
    sm = make_sessionmaker(engine)
    writer = SpanWriter(sm)
    await writer.flush_all()

    app = FastAPI()

    @app.get("/things/{thing_id}")
    async def thing(thing_id: str):
        async with sm() as s:
            await s.execute(text("SELECT 1"))
        return {"id": thing_id}

    app = TraceMiddleware(app)
    parent_trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/things/42", headers={"traceparent": f"00-{parent_trace}-00f067aa0ba902b7-01"})
    assert r.status_code == 200 and r.headers["x-trace-id"] == parent_trace

    await writer.flush_all()
    async with sm() as s:
        spans = (await s.execute(select(Span).where(Span.trace_id == parent_trace))).scalars().all()
    server = [x for x in spans if x.kind == "server"]
    sql = [x for x in spans if x.name.startswith("db ")]
    assert len(server) == 1 and server[0].name == "GET /things/{thing_id}"
    assert server[0].parent_id == "00f067aa0ba902b7"          # joined the caller's trace
    assert server[0].attrs["http.status_code"] == 200
    assert sql and all(x.parent_id == server[0].span_id for x in sql)
    assert "db.statement" in sql[0].attrs
    # writing spans did not itself produce SQL spans
    async with sm() as s:
        names = (await s.execute(select(Span.name))).scalars().all()
    assert not any("insert into spans" in (n or "").lower() for n in names)
    await engine.dispose()
