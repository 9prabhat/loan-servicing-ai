"""OpenTelemetry into Postgres (ADR 0006).

The OTel SDK creates spans; a span processor puts finished spans on a queue; a background task writes
them in batches to the `spans` table. Server spans come from an ASGI middleware that honours W3C
`traceparent`; SQL spans come from cursor events on the app engine; HTTP client spans from the
integration client. Span writes suppress their own SQL spans. No personal data goes into attributes.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import queue
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy import event, insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

log = logging.getLogger(__name__)
propagator = TraceContextTextMapPropagator()
_suppress_sql = contextvars.ContextVar("suppress_sql_spans", default=False)
SKIP_PATHS = ("/health", "/docs", "/openapi.json", "/redoc")


class QueueSpanProcessor(SpanProcessor):
    """on_end is called from whichever thread ends the span, so a thread-safe queue sits between."""

    def __init__(self) -> None:
        self.queue: queue.SimpleQueue[dict] = queue.SimpleQueue()
        self.enabled = True

    def on_start(self, span, parent_context: Context | None = None) -> None:  # noqa: D401
        return None

    def on_end(self, span: ReadableSpan) -> None:
        if not self.enabled:
            return
        ctx = span.get_span_context()
        self.queue.put({
            "span_id": format(ctx.span_id, "016x"),
            "trace_id": format(ctx.trace_id, "032x"),
            "parent_id": format(span.parent.span_id, "016x") if span.parent else None,
            "name": span.name[:120],
            "kind": span.kind.name.lower(),
            "service": span.resource.attributes.get("service.name", "core-backend"),
            "start_at": datetime.fromtimestamp(span.start_time / 1e9, UTC),
            "duration_ms": round((span.end_time - span.start_time) / 1e6, 3),
            "attrs": {k: (v if isinstance(v, (str, int, float, bool)) else list(v)) for k, v in (span.attributes or {}).items()},
            "status": "error" if span.status.status_code == StatusCode.ERROR else "ok",
        })

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


provider = TracerProvider(resource=Resource.create({"service.name": "core-backend"}))
processor = QueueSpanProcessor()
provider.add_span_processor(processor)
tracer = provider.get_tracer("core_backend")


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


def inject_headers(headers: dict) -> dict:
    propagator.inject(headers)
    return headers


class SpanWriter:
    """Drains the queue every 300 ms and inserts in batches."""

    def __init__(self, sessionmaker: async_sessionmaker, interval_s: float = 0.3, batch: int = 500):
        self.sessionmaker, self.interval_s, self.batch = sessionmaker, interval_s, batch
        self._task: asyncio.Task | None = None

    async def flush(self) -> int:
        from .models import Span
        rows: list[dict] = []
        while len(rows) < self.batch:
            try:
                rows.append(processor.queue.get_nowait())
            except queue.Empty:
                break
        if not rows:
            return 0
        token = _suppress_sql.set(True)
        try:
            async with self.sessionmaker() as s:      # Core bulk insert: far cheaper than ORM objects
                await s.execute(insert(Span.__table__), rows)
                await s.commit()
        except Exception:  # telemetry must never break the app
            log.exception("span write failed (%d spans dropped)", len(rows))
        finally:
            _suppress_sql.reset(token)
        return len(rows)

    async def flush_all(self) -> None:
        while await self.flush():
            pass

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.interval_s)
            await self.flush_all()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="span-writer")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.flush_all()


def instrument_engine(engine: AsyncEngine) -> None:
    sync = engine.sync_engine
    dialect = sync.dialect.name

    @event.listens_for(sync, "before_cursor_execute")
    def _before(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
        if _suppress_sql.get() or not trace.get_current_span().get_span_context().is_valid:
            return
        op = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else "SQL"
        table = ""
        low = " ".join(statement.split()).lower()
        for kw in (" from ", "insert into ", "update ", "delete from "):
            if kw in f" {low}":
                table = f" {low}".split(kw, 1)[1].split(" ", 1)[0].strip('"(')
                break
        context._otel_span = tracer.start_span(f"db {op} {table}".strip(), kind=SpanKind.CLIENT, attributes={
            "db.system": dialect, "db.operation": op, "db.table": table,
            "db.statement": " ".join(statement.split())[:400]})   # statement only; parameter values never recorded

    @event.listens_for(sync, "after_cursor_execute")
    def _after(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
        span = getattr(context, "_otel_span", None)
        if span is not None:
            span.end()
            context._otel_span = None

    @event.listens_for(sync, "handle_error")
    def _error(exc_ctx):  # noqa: ANN001
        ctx = exc_ctx.execution_context
        span = getattr(ctx, "_otel_span", None) if ctx else None
        if span is not None:
            span.set_status(Status(StatusCode.ERROR, type(exc_ctx.original_exception).__name__))
            span.end()
            ctx._otel_span = None


class TraceMiddleware:
    """Pure ASGI so the server span covers streamed (SSE) bodies too."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(SKIP_PATHS) or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        carrier = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        ctx = propagator.extract(carrier)
        method = scope["method"]
        with tracer.start_as_current_span(f"{method} {scope['path']}", context=ctx, kind=SpanKind.SERVER) as span:
            status = {"code": 500}
            trace_hex = format(span.get_span_context().trace_id, "032x")

            async def send_wrapper(message):
                if message["type"] == "http.response.start":
                    status["code"] = message["status"]
                    message = dict(message)
                    message["headers"] = list(message.get("headers", [])) + [(b"x-trace-id", trace_hex.encode())]
                await send(message)

            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as e:
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, type(e).__name__))
                raise
            finally:
                route = getattr(scope.get("route"), "path", None) or scope["path"]
                span.update_name(f"{method} {route}")
                span.set_attribute("http.method", method)
                span.set_attribute("http.route", route)
                span.set_attribute("http.status_code", status["code"])
                if status["code"] >= 500:
                    span.set_status(Status(StatusCode.ERROR, str(status["code"])))
