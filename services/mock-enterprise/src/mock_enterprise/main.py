"""mock-enterprise: the lender's systems of record (LMS, CRM, payment links) behind real HTTP."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings
from .crm import models as _crm_models  # noqa: F401  (register tables)
from .crm.router import router as crm_router
from .database import Base, make_engine, make_sessionmaker
from .faults import FaultMiddleware
from .lms import models as _lms_models  # noqa: F401
from .lms.router import router as lms_router
from .payments import models as _pay_models  # noqa: F401
from .payments.router import router as pay_router


class RedactQuery(logging.Filter):
    """Identity lookups carry a mobile or email in the query string: keep it out of access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3 and isinstance(record.args[2], str):
            record.args = record.args[:2] + (record.args[2].split("?", 1)[0],) + record.args[3:]
        return True


logging.getLogger("uvicorn.access").addFilter(RedactQuery())


class FaultConfig(BaseModel):
    latency_ms_min: int | None = None
    latency_ms_max: int | None = None
    fault_rate: float | None = None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    from .clock import configure
    configure(settings.app_today)
    engine = make_engine(settings.mock_database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield
        await engine.dispose()

    app = FastAPI(title="mock-enterprise", version="0.1.0", lifespan=lifespan,
                  description="Mock LMS, CRM and payment links with injected latency and faults.")
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.faults = {"latency_ms_min": settings.mock_latency_ms_min, "latency_ms_max": settings.mock_latency_ms_max,
                        "fault_rate": settings.mock_fault_rate}
    app.add_middleware(FaultMiddleware)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
        return JSONResponse({"error": detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors())
        return JSONResponse({"error": {"code": "invalid_request", "message": msg}}, status_code=400)

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "mock-enterprise"}

    @app.get("/mock/config")
    async def get_config():
        return app.state.faults

    @app.put("/mock/config")
    async def put_config(body: FaultConfig):
        """Change injected latency and fault rate live (demo and tests)."""
        app.state.faults |= body.model_dump(exclude_none=True)
        return app.state.faults

    app.include_router(lms_router)
    app.include_router(crm_router)
    app.include_router(pay_router)
    return app


def app_factory() -> FastAPI:  # uvicorn mock_enterprise.main:app_factory --factory
    return create_app()
