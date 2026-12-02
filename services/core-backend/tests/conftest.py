"""Fixtures: mock-enterprise in-process (seeded), core-backend on a temp SQLite file, stub LLM, in-memory email."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from core_backend.config import Settings
from core_backend.integrations.email import MemorySender
from core_backend.main import create_app
from core_backend.seed import build_seed
from mock_enterprise.config import Settings as MockSettings
from mock_enterprise.main import create_app as create_mock

TODAY = date(2026, 11, 27)
PRIYA = {"identifier": "HL-0042-7781", "date_of_birth": "1989-08-14"}
RAHUL = {"identifier": "9987051247", "date_of_birth": "03/02/1992"}


@pytest.fixture
async def mock():
    app = create_mock(MockSettings(mock_database_url="sqlite+aiosqlite://", app_today=TODAY, mock_latency_ms_min=0,
                                   mock_latency_ms_max=0, mock_fault_rate=0.0, mock_public_url="http://pay.test"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mock") as c:
            lms, crm = build_seed(TODAY)
            assert (await c.post("/lms/import", json=lms)).status_code == 200
            assert (await c.post("/crm/import", json=crm)).status_code == 200
        yield app


@pytest.fixture
def outbox():
    return MemorySender()


@pytest.fixture
async def core(tmp_path, mock, outbox):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/core.db", mock_enterprise_url="http://mock", app_today=TODAY,
                        secret_key="test-secret", admin_username="admin", admin_password="pw", anthropic_api_key=None,
                        openai_api_key=None, gemini_api_key=None, deepseek_api_key=None, aws_region=None, llm_provider="stub", jobs_enabled=False,
                        telemetry_enabled=True, voice_agent_url=None, _env_file=None)
    app = create_app(settings, mock_transport=httpx.ASGITransport(app=mock), email_sender=outbox)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(core):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=core), base_url="http://core") as c:
        yield c


class Convo:
    def __init__(self, client: httpx.AsyncClient, workflow: str = "loan_servicing", channel: str = "chat"):
        self.client, self.workflow, self.channel = client, workflow, channel

    async def start(self) -> "Convo":
        r = await self.client.post("/v1/conversations", json={"workflow": self.workflow, "channel": self.channel})
        assert r.status_code == 201, r.text
        d = r.json()
        self.id, self.token, self.greeting = d["conversation_id"], d["token"], d["greeting"]
        self.h = {"Authorization": f"Bearer {self.token}"}
        return self

    async def say(self, text: str = "", event: str | None = None, channel: str | None = None) -> list[tuple[str, dict]]:
        body = {"conversation_id": self.id, "text": text, "channel": channel or self.channel} | ({"event": event} if event else {})
        r = await self.client.post("/v1/agent/turns", json=body, headers=self.h)
        assert r.status_code == 200, r.text
        return parse_sse(r.text)

    async def verify(self, details: dict) -> dict:
        r = await self.client.post(f"/v1/conversations/{self.id}/verify", json=details, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()


def parse_sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        ev = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if ev:
            out.append((ev, data))
    return out


def text_of(events) -> str:
    return " ".join(d["text"] for e, d in events if e == "text")


def tools_of(events) -> list[str]:
    return [d["tool"] for e, d in events if e == "tool_started"]


def cards_of(events) -> list[dict]:
    return [d for e, d in events if e == "card"]


async def admin_token(client) -> dict:
    r = await client.post("/v1/admin/login", json={"username": "admin", "password": "pw"})
    return {"Authorization": f"Bearer {r.json()['token']}"}
