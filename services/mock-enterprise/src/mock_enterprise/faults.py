"""Injected latency and failures, so the core-backend's timeouts and retries are exercised for real.

Every route except health, docs, the seed imports and the customer-facing pay page waits a random
50-120 ms (configurable) and fails with 503 at MOCK_FAULT_RATE. `PUT /mock/config` changes both live.
"""

from __future__ import annotations

import asyncio
import random

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

EXEMPT = ("/health", "/docs", "/openapi.json", "/lms/import", "/crm/import", "/pay/", "/mock/")


class FaultMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith(EXEMPT):
            cfg = request.app.state.faults
            lo, hi = cfg["latency_ms_min"], cfg["latency_ms_max"]
            if hi > 0:
                await asyncio.sleep(random.uniform(lo, hi) / 1000)
            if cfg["fault_rate"] and random.random() < cfg["fault_rate"]:
                return JSONResponse({"error": {"code": "upstream_fault", "message": "Injected fault."}}, status_code=503)
        return await call_next(request)
