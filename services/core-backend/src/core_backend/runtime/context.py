from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.ext.asyncio import async_sessionmaker

from ..config import Settings
from ..identity.service import IdentityService
from ..integrations.crm import CRMClient
from ..integrations.email import EmailSender
from ..integrations.lms import LMSClient
from ..integrations.payments import PaymentsClient
from .workflow_config import Workflow


@dataclass
class Clients:
    lms: LMSClient
    crm: CRMClient
    payments: PaymentsClient
    email: EmailSender
    identity: IdentityService


@dataclass
class TurnContext:
    """What a tool may use. The customer comes from the verified conversation, never from tool arguments."""
    conversation_id: str
    turn_id: str
    channel: str
    workflow: Workflow
    today: date
    clients: Clients
    sessionmaker: async_sessionmaker
    settings: Settings
    customer_id: str | None = None
    customer_first_name: str | None = None
    cards: list[dict] = field(default_factory=list)   # extra cards a tool wants shown (e.g. emailed document)

    @property
    def lms(self) -> LMSClient:
        return self.clients.lms

    @property
    def crm(self) -> CRMClient:
        return self.clients.crm

    @property
    def verified(self) -> bool:
        return self.customer_id is not None
