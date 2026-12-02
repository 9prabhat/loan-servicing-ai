"""Transactional email over SMTP. In the demo Mailpit listens on localhost:1025 and shows every email."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from email.message import EmailMessage

import aiosmtplib
from opentelemetry.trace import SpanKind, Status, StatusCode

from ..telemetry import tracer

log = logging.getLogger(__name__)


@dataclass
class OutgoingEmail:
    to: str
    subject: str
    text: str
    attachment_name: str | None = None
    attachment: bytes | None = None


class EmailSender:
    async def send(self, email: OutgoingEmail) -> str:  # returns provider message id
        raise NotImplementedError


class SmtpSender(EmailSender):
    def __init__(self, host: str, port: int, sender: str, username: str | None = None, password: str | None = None,
                 starttls: bool = False, timeout_s: float = 5.0):
        self.host, self.port, self.sender = host, port, sender
        self.username, self.password, self.starttls, self.timeout_s = username, password, starttls, timeout_s

    async def send(self, email: OutgoingEmail) -> str:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, email.to, email.subject
        msg.set_content(email.text)
        if email.attachment:
            msg.add_attachment(email.attachment, maintype="application", subtype="pdf", filename=email.attachment_name)
        last: Exception | None = None
        for attempt in range(2):   # one retry on a connection error
            with tracer.start_as_current_span("smtp send", kind=SpanKind.CLIENT) as span:
                span.set_attribute("peer.service", "smtp")
                span.set_attribute("retry.attempt", attempt)
                try:
                    await aiosmtplib.send(msg, hostname=self.host, port=self.port, username=self.username,
                                          password=self.password, start_tls=self.starttls, timeout=self.timeout_s)
                    return msg.get("Message-ID") or f"smtp-{id(msg)}"
                except (aiosmtplib.SMTPConnectError, aiosmtplib.SMTPServerDisconnected, OSError) as e:
                    span.set_status(Status(StatusCode.ERROR, type(e).__name__))
                    last = e
        raise last or RuntimeError("smtp send failed")


@dataclass
class MemorySender(EmailSender):
    """Used by tests: keeps sent emails in a list."""
    outbox: list[OutgoingEmail] = field(default_factory=list)

    async def send(self, email: OutgoingEmail) -> str:
        self.outbox.append(email)
        return f"mem-{len(self.outbox)}"
