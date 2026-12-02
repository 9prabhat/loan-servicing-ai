from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..common import ApiError, Session, get_session, new_id, not_found, to_paise
from . import service as svc
from .models import PromiseToPay, ServiceRequest, SrEvent

router = APIRouter(prefix="/crm", tags=["CRM"])


class SrIn(BaseModel):
    customer_id: str
    loan_id: str | None = None
    category: str
    priority: str = Field(default="normal", pattern=r"^(low|normal|high|urgent)$")
    description: str = Field(max_length=4000)
    created_via: str = Field(default="chat", pattern=r"^(chat|voice|admin|seed)$")
    source_conversation: str | None = None


class SrPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    resolution_note: str | None = None
    priority: str | None = Field(default=None, pattern=r"^(low|normal|high|urgent)$")
    actor: str = "ops"


class PtpIn(BaseModel):
    customer_id: str
    loan_id: str
    ptp_date: date
    amount: str
    delay_reason: str | None = None
    source_conversation: str | None = None


@router.post("/service-requests")
async def create_sr(body: SrIn, s: Session = Depends(get_session), idempotency_key: str | None = Header(None)):
    if not idempotency_key:
        raise ApiError(400, "invalid_request", "Idempotency-Key header is required.")
    sr, outcome = await svc.create(s, body.model_dump(), idempotency_key)
    await s.commit()
    return svc.sr_dict(sr, outcome=outcome, merged=outcome == "merged")


@router.get("/service-requests")
async def list_srs(customer_id: str | None = None, loan_id: str | None = None, status: str | None = None,
                   category: str | None = None, limit: int = Query(100, le=500), offset: int = 0,
                   s: Session = Depends(get_session)):
    stmt = select(ServiceRequest).order_by(ServiceRequest.created_at.desc())
    count = select(func.count()).select_from(ServiceRequest)
    conds = []
    if customer_id:
        conds.append(ServiceRequest.customer_id == customer_id)
    if loan_id:
        conds.append(ServiceRequest.loan_id == loan_id)
    if status == "open":
        conds.append(svc.open_filter())
    elif status:
        conds.append(ServiceRequest.status == status)
    if category:
        conds.append(ServiceRequest.category == category)
    for c in conds:
        stmt, count = stmt.where(c), count.where(c)
    rows = (await s.execute(stmt.limit(limit).offset(offset))).scalars().all()
    return {"total": (await s.execute(count)).scalar_one(),
            "items": [svc.sr_dict(r, await svc.events_of(s, r.sr_id)) for r in rows]}


@router.get("/service-requests/{sr_id}")
async def get_sr(sr_id: str, s: Session = Depends(get_session)):
    sr = await s.get(ServiceRequest, sr_id.upper())
    if not sr:
        raise not_found("Service request")
    return svc.sr_dict(sr, await svc.events_of(s, sr.sr_id))


@router.patch("/service-requests/{sr_id}")
async def patch_sr(sr_id: str, body: SrPatch, s: Session = Depends(get_session)):
    sr = await svc.update(s, sr_id.upper(), body.model_dump(exclude_none=True))
    await s.commit()
    return svc.sr_dict(sr, await svc.events_of(s, sr.sr_id))


@router.post("/promises-to-pay")
async def create_ptp(body: PtpIn, s: Session = Depends(get_session), idempotency_key: str | None = Header(None)):
    if not idempotency_key:
        raise ApiError(400, "invalid_request", "Idempotency-Key header is required.")
    existing = (await s.execute(select(PromiseToPay).where(PromiseToPay.idempotency_key == idempotency_key))).scalar_one_or_none()
    if existing:
        return svc.ptp_dict(existing) | {"outcome": "replayed"}
    p = PromiseToPay(id=new_id("PTP", 10), customer_id=body.customer_id, loan_id=body.loan_id, ptp_date=body.ptp_date,
                     amount_paise=to_paise(body.amount), delay_reason=body.delay_reason, status="open",
                     source_conversation=body.source_conversation, idempotency_key=idempotency_key, created_at=svc.now())
    s.add(p)
    await s.commit()
    return svc.ptp_dict(p) | {"outcome": "created"}


@router.get("/promises-to-pay")
async def list_ptps(customer_id: str | None = None, loan_id: str | None = None, s: Session = Depends(get_session)):
    stmt = select(PromiseToPay).order_by(PromiseToPay.created_at.desc())
    if customer_id:
        stmt = stmt.where(PromiseToPay.customer_id == customer_id)
    if loan_id:
        stmt = stmt.where(PromiseToPay.loan_id == loan_id)
    return {"items": [svc.ptp_dict(p) for p in (await s.execute(stmt)).scalars()]}


class SrImport(BaseModel):
    sr_id: str
    customer_id: str
    loan_id: str | None = None
    category: str
    priority: str = "normal"
    status: str
    description: str
    resolution_note: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None
    events: list[dict] = []


class CrmImport(BaseModel):
    reset: bool = False
    service_requests: list[SrImport] = []


@router.post("/import")
async def bulk_import(body: CrmImport, s: Session = Depends(get_session)):
    if body.reset:
        await svc.reset(s)
        await s.flush()
    from datetime import timedelta
    for r in body.service_requests:
        s.add(ServiceRequest(sr_id=r.sr_id, customer_id=r.customer_id, loan_id=r.loan_id, category=r.category,
                             priority=r.priority, status=r.status, description=r.description,
                             resolution_note=r.resolution_note, created_via="seed",
                             sla_due_at=r.created_at + timedelta(hours=svc.SLA_HOURS.get(r.category, 72)),
                             created_at=r.created_at, updated_at=r.resolved_at or r.created_at, resolved_at=r.resolved_at))
        await s.flush()
        for e in r.events:
            s.add(SrEvent(id=new_id("EV", 12), sr_id=r.sr_id, at=datetime.fromisoformat(e["at"]), actor=e.get("actor", "ops"),
                          from_status=e.get("from_status"), to_status=e.get("to_status"), note=e.get("note")))
    await s.commit()
    return {"service_requests": len(body.service_requests)}
