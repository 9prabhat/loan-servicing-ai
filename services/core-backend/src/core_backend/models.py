"""core-backend tables: conversations and their evidence. No loan data lives here (the LMS owns it)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .clock import now
from .database import Base

TS = DateTime(timezone=True)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(40))
    workflow_version: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(8))            # channel it started on
    status: Mapped[str] = mapped_column(String(10), default="active")   # active | ended
    customer_ref: Mapped[str | None] = mapped_column(String(16), index=True)
    customer_first_name: Mapped[str | None] = mapped_column(String(60))
    verified_at: Mapped[datetime | None] = mapped_column(TS)
    identifier_type: Mapped[str | None] = mapped_column(String(12))
    llm_provider: Mapped[str | None] = mapped_column(String(20))
    llm_model: Mapped[str | None] = mapped_column(String(80))
    started_at: Mapped[datetime] = mapped_column(TS, default=now, index=True)
    last_activity_at: Mapped[datetime] = mapped_column(TS, default=now)
    ended_at: Mapped[datetime | None] = mapped_column(TS)
    end_reason: Mapped[str | None] = mapped_column(String(30))
    used_voice: Mapped[bool] = mapped_column(Boolean, default=False)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    turn_id: Mapped[str | None] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(10))               # user | assistant
    channel: Mapped[str] = mapped_column(String(8), default="chat")
    text: Mapped[str] = mapped_column(Text)
    spoken_text: Mapped[str | None] = mapped_column(Text)        # voice barge-in: what the caller actually heard
    redacted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class Turn(Base):
    __tablename__ = "turns"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    channel: Mapped[str] = mapped_column(String(8))
    trace_id: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(100))
    first_text_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    gate_refusals: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="ok")
    created_at: Mapped[datetime] = mapped_column(TS, default=now, index=True)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    turn_id: Mapped[str | None] = mapped_column(String(40))
    tool: Mapped[str] = mapped_column(String(40))
    args_redacted: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(10))              # ok | error | invalid | denied | replayed
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), index=True)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)


class IdentityCheck(Base):
    __tablename__ = "identity_checks"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    identifier_type: Mapped[str] = mapped_column(String(12))
    identifier_hash: Mapped[str] = mapped_column(String(64), index=True)
    outcome: Mapped[str] = mapped_column(String(10))            # matched | mismatch | locked
    try_no: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(8), default="chat")
    at: Mapped[datetime] = mapped_column(TS, default=now, index=True)


class ChatCard(Base):
    __tablename__ = "chat_cards"
    card_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    tool_call_id: Mapped[str | None] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(TS, default=now)
    pdf_downloaded_at: Mapped[datetime | None] = mapped_column(TS)


class EmailMessage(Base):
    __tablename__ = "email_messages"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    card_id: Mapped[str | None] = mapped_column(String(40))
    document: Mapped[str] = mapped_column(String(24))
    loan_id: Mapped[str] = mapped_column(String(16))
    to_masked: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10))              # sent | failed
    provider_msg_id: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(TS, default=now)


class ConversationInsight(Base):
    __tablename__ = "conversation_insights"
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), primary_key=True)
    summary: Mapped[str | None] = mapped_column(Text)
    intents: Mapped[list | None] = mapped_column(JSON)
    sentiment_start: Mapped[str | None] = mapped_column(String(10))
    sentiment_end: Mapped[str | None] = mapped_column(String(10))
    resolution: Mapped[str | None] = mapped_column(String(20))
    csat: Mapped[int | None] = mapped_column(Integer)
    feedback: Mapped[str | None] = mapped_column(Text)
    workflow_fields: Mapped[dict | None] = mapped_column(JSON)
    generated_by: Mapped[str | None] = mapped_column(String(100))
    generated_at: Mapped[datetime | None] = mapped_column(TS)


class VoiceTurnMetric(Base):
    __tablename__ = "voice_turn_metrics"
    turn_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    stt_ms: Mapped[int | None] = mapped_column(Integer)
    llm_ttfb_ms: Mapped[int | None] = mapped_column(Integer)
    tts_ttfb_ms: Mapped[int | None] = mapped_column(Integer)
    e2e_ms: Mapped[int | None] = mapped_column(Integer)
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=now, index=True)


class Span(Base):
    __tablename__ = "spans"
    span_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(32), index=True)
    parent_id: Mapped[str | None] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10))
    service: Mapped[str] = mapped_column(String(30), default="core-backend")
    start_at: Mapped[datetime] = mapped_column(TS, index=True)
    duration_ms: Mapped[float] = mapped_column(Float)
    attrs: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(8), default="ok")

    __table_args__ = (Index("ix_spans_name_start", "name", "start_at"),)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(TS, default=now)
    updated_by: Mapped[str | None] = mapped_column(String(60))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, default=now, index=True)
    actor: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[dict | None] = mapped_column(JSON)
