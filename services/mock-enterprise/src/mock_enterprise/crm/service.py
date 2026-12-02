"""CRM behaviour, modelled on a Salesforce-style Case: idempotent create, merge into an open request,
status history, SLAs by category."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..common import ApiError, money, new_id, not_found
from .models import PromiseToPay, ServiceRequest, SrEvent

SLA_HOURS = {
    "payment_not_reflecting": 48, "charge_dispute": 72, "noc_request": 168, "contact_change": 24,
    "foreclosure_letter": 72, "callback": 4, "payment_dispute": 48, "hardship_request": 72,
    "settlement_request": 120, "general": 72,
}
OPEN = ("new", "assigned", "in_progress", "pending_customer")
TRANSITIONS = {
    "new": {"assigned", "in_progress", "resolved"},
    "assigned": {"in_progress", "resolved"},
    "in_progress": {"pending_customer", "resolved"},
    "pending_customer": {"in_progress", "resolved"},
    "resolved": {"closed", "in_progress"},   # reopen within 7 days
    "closed": set(),
}


def now() -> datetime:
    from ..clock import now as business_now
    return business_now()


def aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=UTC) if d is not None and d.tzinfo is None else d


def sr_dict(sr: ServiceRequest, events: list[SrEvent] | None = None, **extra) -> dict:
    d = {"sr_id": sr.sr_id, "customer_id": sr.customer_id, "loan_id": sr.loan_id, "category": sr.category,
         "priority": sr.priority, "status": sr.status, "description": sr.description, "resolution_note": sr.resolution_note,
         "sla_due_at": aware(sr.sla_due_at).isoformat(), "sla_hours": SLA_HOURS.get(sr.category, 72),
         "created_via": sr.created_via, "created_at": aware(sr.created_at).isoformat(),
         "updated_at": aware(sr.updated_at).isoformat(),
         "resolved_at": aware(sr.resolved_at).isoformat() if sr.resolved_at else None} | extra
    if events is not None:
        d["events"] = [{"at": aware(e.at).isoformat(), "actor": e.actor, "from_status": e.from_status,
                        "to_status": e.to_status, "note": e.note} for e in events]
    return d


async def events_of(s: AsyncSession, sr_id: str) -> list[SrEvent]:
    return list((await s.execute(select(SrEvent).where(SrEvent.sr_id == sr_id).order_by(SrEvent.at, SrEvent.id))).scalars())


async def new_sr_id(s: AsyncSession) -> str:
    while True:
        sr_id = f"SR-{random.randint(100000, 999999)}"
        if not await s.get(ServiceRequest, sr_id):
            return sr_id


async def create(s: AsyncSession, body: dict, key: str) -> tuple[ServiceRequest, str]:
    """Returns (request, outcome) with outcome created | replayed | merged."""
    existing = (await s.execute(select(ServiceRequest).where(ServiceRequest.idempotency_key == key))).scalar_one_or_none()
    if existing:
        return existing, "replayed"
    ev = (await s.execute(select(SrEvent).where(SrEvent.idempotency_key == key))).scalar_one_or_none()
    if ev:
        return await s.get(ServiceRequest, ev.sr_id), "replayed"
    category = body["category"]
    if category not in SLA_HOURS:
        raise ApiError(400, "invalid_request", f"Unknown category {category}.")
    if body.get("loan_id"):
        open_sr = (await s.execute(select(ServiceRequest).where(
            ServiceRequest.loan_id == body["loan_id"], ServiceRequest.category == category,
            ServiceRequest.status.in_(OPEN)).order_by(ServiceRequest.created_at.desc()).limit(1))).scalar_one_or_none()
        if open_sr:
            s.add(SrEvent(id=new_id("EV", 12), sr_id=open_sr.sr_id, at=now(), actor="customer", note=
                          f"Customer raised this again: {body.get('description', '')}".strip(), idempotency_key=key))
            open_sr.updated_at = now()
            return open_sr, "merged"
    t = now()
    sr = ServiceRequest(sr_id=await new_sr_id(s), customer_id=body["customer_id"], loan_id=body.get("loan_id"),
                        category=category, priority=body.get("priority", "normal"), status="new",
                        description=body.get("description", ""), sla_due_at=t + timedelta(hours=SLA_HOURS[category]),
                        created_via=body.get("created_via", "chat"), source_conversation=body.get("source_conversation"),
                        idempotency_key=key, created_at=t, updated_at=t)
    s.add(sr)
    await s.flush()
    s.add(SrEvent(id=new_id("EV", 12), sr_id=sr.sr_id, at=t, actor=body.get("created_via", "chat"), to_status="new",
                  note="Request raised."))
    return sr, "created"


async def update(s: AsyncSession, sr_id: str, body: dict) -> ServiceRequest:
    sr = await s.get(ServiceRequest, sr_id)
    if not sr:
        raise not_found("Service request")
    to = body.get("status")
    actor = body.get("actor", "ops")
    if to and to != sr.status:
        if to not in TRANSITIONS.get(sr.status, set()):
            raise ApiError(409, "invalid_transition", f"Cannot move from {sr.status} to {to}.")
        if sr.status == "resolved" and to == "in_progress" and sr.resolved_at and now() - aware(sr.resolved_at) > timedelta(days=7):
            raise ApiError(409, "invalid_transition", "Reopen is allowed only within 7 days of resolution.")
        s.add(SrEvent(id=new_id("EV", 12), sr_id=sr_id, at=now(), actor=actor, from_status=sr.status, to_status=to,
                      note=body.get("note")))
        sr.status = to
        if to == "resolved":
            sr.resolved_at = now()
            sr.resolution_note = body.get("resolution_note") or body.get("note") or sr.resolution_note
    elif body.get("note"):
        s.add(SrEvent(id=new_id("EV", 12), sr_id=sr_id, at=now(), actor=actor, note=body["note"]))
    if body.get("priority"):
        sr.priority = body["priority"]
    if body.get("resolution_note") and to != "resolved":
        sr.resolution_note = body["resolution_note"]
    sr.updated_at = now()
    return sr


def ptp_dict(p: PromiseToPay) -> dict:
    return {"id": p.id, "customer_id": p.customer_id, "loan_id": p.loan_id, "ptp_date": p.ptp_date.isoformat(),
            "amount": money(p.amount_paise), "delay_reason": p.delay_reason, "status": p.status,
            "created_at": aware(p.created_at).isoformat()}


async def reset(s: AsyncSession) -> None:
    for model in (SrEvent, ServiceRequest, PromiseToPay):
        await s.execute(delete(model))


def open_filter():
    return or_(*[ServiceRequest.status == st for st in OPEN])
