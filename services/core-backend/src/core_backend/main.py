"""core-backend: the Workflow Runtime behind the customer, voice and admin APIs."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import clock
from .api import customer
from .api.admin import auth as admin_auth
from .api.admin import conversations as admin_conversations
from .api.admin import data as admin_data
from .api.admin import metrics as admin_metrics
from .api.admin import models_admin
from .config import Settings, get_settings
from .database import init_db, make_engine, make_sessionmaker
from .identity.service import IdentityService
from .insights.jobs import Jobs
from .integrations.crm import CRMClient
from .integrations.email import EmailSender, SmtpSender
from .integrations.http import ServiceClient
from .integrations.llm.catalog import Catalog
from .integrations.lms import LMSClient
from .integrations.payments import PaymentsClient
from .runtime.context import Clients
from .runtime.loop import Runtime
from .runtime.workflow_config import load_workflows
from .telemetry import SpanWriter, TraceMiddleware, instrument_engine, processor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)   # its request lines would carry identifiers


class RedactQuery(logging.Filter):
    """Access logs keep the path but never the query string (PDF links carry the conversation token)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3 and isinstance(record.args[2], str):
            record.args = record.args[:2] + (record.args[2].split("?", 1)[0],) + record.args[3:]
        return True


logging.getLogger("uvicorn.access").addFilter(RedactQuery())


def create_app(settings: Settings | None = None, *, mock_transport: httpx.AsyncBaseTransport | None = None,
               email_sender: EmailSender | None = None) -> FastAPI:
    settings = settings or get_settings()
    clock.configure(settings.app_today)
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    http = ServiceClient("mock-enterprise", settings.mock_enterprise_url, timeout_s=settings.integration_timeout_s,
                         transport=mock_transport)
    lms = LMSClient(http)
    clients = Clients(lms=lms, crm=CRMClient(http), payments=PaymentsClient(http), identity=IdentityService(lms, sessionmaker),
                      email=email_sender or SmtpSender(settings.smtp_host, settings.smtp_port, settings.smtp_from,
                                                        settings.smtp_username, settings.smtp_password, settings.smtp_starttls))
    rt = Runtime(settings=settings, sessionmaker=sessionmaker, clients=clients, catalog=Catalog(settings),
                 workflows=load_workflows())
    jobs = Jobs(rt, settings.insights_quiet_minutes)
    writer = SpanWriter(sessionmaker)
    processor.enabled = settings.telemetry_enabled

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await init_db(engine)
        if settings.telemetry_enabled:
            instrument_engine(engine)
            writer.start()
        if settings.jobs_enabled:
            jobs.start()
        yield
        await jobs.stop()
        await writer.stop()
        await http.aclose()
        await engine.dispose()

    app = FastAPI(title="core-backend", version="0.1.0", lifespan=lifespan,
                  description="Loan servicing AI: Workflow Runtime, identity, cards, insights and telemetry.")
    app.state.settings, app.state.runtime, app.state.jobs, app.state.span_writer = settings, rt, jobs, writer
    app.add_middleware(TraceMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins(), allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["x-trace-id"])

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
        return {"status": "ok", "service": "core-backend", "today": clock.today().isoformat()}

    for r in (customer.router, admin_auth.router, admin_data.router, admin_conversations.router, admin_metrics.router,
              models_admin.router):
        app.include_router(r)
    return app


def app_factory() -> FastAPI:  # uvicorn core_backend.main:app_factory --factory
    return create_app()
