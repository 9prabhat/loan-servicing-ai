"""One HTTP client for every integration: timeouts, retries on reads, idempotency keys on writes,
a client span per call, and W3C traceparent on every request."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
from opentelemetry.trace import SpanKind, Status, StatusCode

from ..telemetry import inject_headers, tracer

log = logging.getLogger(__name__)
READ_BACKOFF_S = (0.1, 0.3)


class UpstreamError(Exception):
    """The system could not be reached or failed after retries."""

    def __init__(self, service: str, message: str, status: int | None = None):
        super().__init__(f"{service}: {message}")
        self.service, self.status = service, status


class NotFound(Exception):
    """A missing record, or one the verified customer does not own. Callers cannot tell which."""


class Conflict(Exception):
    def __init__(self, message: str):
        super().__init__(message)


class ServiceClient:
    def __init__(self, service: str, base_url: str, timeout_s: float = 2.0, transport: httpx.AsyncBaseTransport | None = None):
        self.service = service
        self.client = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout_s), transport=transport)

    async def aclose(self) -> None:
        await self.client.aclose()

    async def request(self, method: str, path: str, *, route: str | None = None, params: dict | None = None,
                      json: Any = None, idempotency_key: str | None = None) -> Any:
        """Reads (GET) retry twice with 100/300 ms backoff on connection errors, timeouts and 5xx.
        Writes never retry here; they carry an Idempotency-Key so a caller-level retry is safe."""
        attempts = 1 + (len(READ_BACKOFF_S) if method == "GET" else 0)
        last: Exception | None = None
        for attempt in range(attempts):
            with tracer.start_as_current_span(f"{self.service} {method} {route or path}", kind=SpanKind.CLIENT) as span:
                span.set_attribute("peer.service", self.service)
                span.set_attribute("http.method", method)
                span.set_attribute("http.route", route or path)
                span.set_attribute("retry.attempt", attempt)
                headers = inject_headers({})
                if idempotency_key:
                    headers["Idempotency-Key"] = idempotency_key
                try:
                    r = await self.client.request(method, path, params=params, json=json, headers=headers)
                    span.set_attribute("http.status_code", r.status_code)
                except (httpx.TimeoutException, httpx.TransportError) as e:
                    span.set_status(Status(StatusCode.ERROR, type(e).__name__))
                    last = UpstreamError(self.service, type(e).__name__)
                else:
                    if r.status_code < 400:
                        return r.json()
                    if r.status_code == 404:
                        raise NotFound(path)
                    if r.status_code == 409:
                        raise Conflict(r.json().get("error", {}).get("message", "conflict"))
                    if r.status_code < 500:
                        msg = r.json().get("error", {}).get("message", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
                        span.set_status(Status(StatusCode.ERROR, str(r.status_code)))
                        raise UpstreamError(self.service, msg, r.status_code)
                    span.set_status(Status(StatusCode.ERROR, str(r.status_code)))
                    last = UpstreamError(self.service, f"HTTP {r.status_code}", r.status_code)
            if attempt < attempts - 1:
                await asyncio.sleep(READ_BACKOFF_S[attempt])
        assert last is not None
        raise last
