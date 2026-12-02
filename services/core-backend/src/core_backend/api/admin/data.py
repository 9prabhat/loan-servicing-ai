"""Admin: customers, loans (schedule generated on save), payments, service requests, audit log."""

from __future__ import annotations

import asyncio
import csv
import io
import random
from datetime import date
from typing import Literal

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ... import clock
from ...finance import D, Position, Row, emi, foreclosure_quote, position, schedule
from ...ids import new_id
from ...integrations.http import Conflict, NotFound, UpstreamError
from ...models import AuditLog
from ...security import mask_digits, mask_email
from ..deps import admin
from ..errors import ApiError, not_found

router = APIRouter(prefix="/v1/admin", tags=["Admin"])


async def audit(request: Request, actor: str, action: str, target: str | None, detail: dict | None = None) -> None:
    async with request.app.state.runtime.sessionmaker() as s:
        s.add(AuditLog(id=new_id("au"), actor=f"admin:{actor}", action=action, target=target, detail=detail))
        await s.commit()


def clients(request: Request):
    return request.app.state.runtime.clients


async def call(coro):
    try:
        return await coro
    except NotFound as e:
        raise not_found() from e
    except Conflict as e:
        raise ApiError(409, "conflict", str(e)) from e
    except UpstreamError as e:
        if e.status and 400 <= e.status < 500:
            raise ApiError(400, "invalid_request", str(e).split(": ", 1)[-1]) from e
        raise ApiError(503, "upstream_unavailable", "The loan system is unavailable.") from e


async def optional(coro):
    """For secondary sections of a page: an outage comes back as None (shown as unavailable), not a failed page."""
    try:
        return await coro
    except UpstreamError:
        return None


# ---- customers ------------------------------------------------------------------------------------

class CustomerIn(BaseModel):
    name: str = Field(min_length=2)
    mobile: str = Field(pattern=r"^[6-9]\d{9}$")
    email: str | None = None
    dob: date
    father_name: str = Field(min_length=2)
    city: str | None = None


class CustomerPatch(BaseModel):
    name: str | None = None
    mobile: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")
    email: str | None = None
    dob: date | None = None
    father_name: str | None = None
    city: str | None = None


# Mobile and email are contact details; date of birth and father's name are what a customer answers to pass the
# identity check in chat and on calls. Admin responses carry them masked. The real value comes one field at a time
# from POST /customers/{id}/reveal, and each reveal is written to the audit log.
SECRET_FIELDS = ("mobile", "email", "dob", "father_name")
HIDDEN = "••••••"


def masked(c: dict) -> dict:
    return {k: v for k, v in c.items() if k not in SECRET_FIELDS} | {
        "mobile": mask_digits(c.get("mobile")), "email": mask_email(c.get("email")), "dob": HIDDEN, "father_name": HIDDEN}


@router.get("/customers")
async def list_customers(request: Request, q: str | None = None, limit: int = 50, offset: int = 0, user: str = Depends(admin)):
    data = await call(clients(request).lms.list_customers(q, limit, offset))
    for c in data["items"]:
        c["mobile_masked"] = mask_digits(c.pop("mobile"))
        c["email"] = mask_email(c.get("email"))
    return data


@router.post("/customers", status_code=201)
async def create_customer(body: CustomerIn, request: Request, user: str = Depends(admin)):
    c = await call(clients(request).lms.create_customer(body.model_dump(mode="json")))
    await audit(request, user, "customer.create", c["customer_id"])
    return masked(c)


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: str, request: Request, user: str = Depends(admin)):
    """The customer page: profile (masked), each loan with its position, totals across loans, and the customer's
    service requests and promises to pay (null if the CRM is down)."""
    lms, crm = clients(request).lms, clients(request).crm
    c = await call(lms.get_customer(customer_id))
    loans, srs, ptps = await asyncio.gather(
        call(lms.list_loans(customer_id=customer_id)),
        optional(crm.list_service_requests(customer_id=customer_id, limit=50)), optional(crm.list_promises_to_pay(customer_id=customer_id)))
    scheds = await asyncio.gather(*(call(lms.get_schedule(x["loan_id"])) for x in loans))
    today = clock.today()
    positions = [position([Row.from_lms(r) for r in s], today, D(x["principal"])) for x, s in zip(loans, scheds)]
    return masked(c) | {
        "loans": [x | {"position": position_json(p)} for x, p in zip(loans, positions)],
        "totals": {"principal_outstanding": f"{sum((p.principal_outstanding for p in positions), D('0')):.2f}",
                   "monthly_emi": f"{sum((D(x['emi']) for x in loans if x['status'] == 'active'), D('0')):.2f}",
                   "overdue_amount": f"{sum((p.overdue_amount for p in positions), D('0')):.2f}",
                   "overdue_count": sum(len(p.overdue_emis) for p in positions),
                   "open_requests": None if srs is None else sum(r["status"] not in ("resolved", "closed") for r in srs["items"])},
        "service_requests": srs["items"] if srs is not None else None,
        "promises_to_pay": ptps["items"] if ptps is not None else None,
    }


@router.patch("/customers/{customer_id}")
async def patch_customer(customer_id: str, body: CustomerPatch, request: Request, user: str = Depends(admin)):
    c = await call(clients(request).lms.patch_customer(customer_id, body.model_dump(mode="json", exclude_unset=True)))
    await audit(request, user, "customer.update", customer_id, {"fields": sorted(body.model_dump(exclude_unset=True))})
    request.app.state.runtime.invalidate_loans(customer_id)
    return masked(c)


class RevealIn(BaseModel):
    field: Literal["mobile", "email", "dob", "father_name"]


@router.post("/customers/{customer_id}/reveal")
async def reveal(customer_id: str, body: RevealIn, request: Request, user: str = Depends(admin)):
    """One masked field in full. The audit entry is written before the value is returned."""
    c = await call(clients(request).lms.get_customer(customer_id, secrets=True))
    await audit(request, user, "customer.reveal", customer_id, {"field": body.field})
    return {"field": body.field, "value": c.get(body.field)}


# ---- loans --------------------------------------------------------------------------------------

def position_json(pos: Position) -> dict:
    return {"principal_outstanding": f"{pos.principal_outstanding:.2f}", "overdue_amount": f"{pos.overdue_amount:.2f}",
            "overdue_count": len(pos.overdue_emis), "emis_left": pos.emis_left,
            "next_due_date": pos.next_due.due_date.isoformat() if pos.next_due else None,
            "next_due_amount": f"{pos.next_due.emi:.2f}" if pos.next_due else None}


class LoanIn(BaseModel):
    customer_id: str
    loan_id: str | None = Field(default=None, pattern=r"^(HL|PL|AL)-\d{4}-\d{4}$")
    product: str = Field(pattern=r"^(HL|PL|AL)$")
    purpose: str = Field(default="personal", pattern=r"^(personal|business)$")
    principal: str = Field(pattern=r"^\d+(\.\d{1,2})?$")
    annual_rate: str = Field(pattern=r"^\d{1,2}(\.\d{1,2})?$")
    rate_type: str = Field(pattern=r"^(fixed|floating)$")
    tenure_months: int = Field(gt=0, le=480)
    disbursed_on: date
    first_due_date: date


def build(body: LoanIn) -> dict:
    if body.first_due_date <= body.disbursed_on:
        raise ApiError(400, "invalid_request", "The first EMI must fall after disbursal.")
    rows = schedule(D(body.principal), D(body.annual_rate), body.tenure_months, body.first_due_date)
    loan_id = body.loan_id or f"{body.product}-{random.randint(1, 9999):04d}-{random.randint(1000, 9999):04d}"
    return {"loan_id": loan_id, "customer_id": body.customer_id, "product": body.product, "purpose": body.purpose,
            "principal": f"{D(body.principal):.2f}", "annual_rate": body.annual_rate, "rate_type": body.rate_type,
            "tenure_months": body.tenure_months, "emi": f"{emi(D(body.principal), D(body.annual_rate), body.tenure_months):.2f}",
            "disbursed_on": body.disbursed_on.isoformat(), "first_due_date": body.first_due_date.isoformat(), "status": "active",
            "instalments": [r.as_dict() for r in rows]}


@router.get("/loans/preview")
async def preview(principal: str, annual_rate: str, tenure_months: int, first_due_date: date, user: str = Depends(admin)):
    """Live EMI and schedule preview for the Add loan form."""
    if tenure_months <= 0 or tenure_months > 480:
        raise ApiError(400, "invalid_request", "Tenure must be 1-480 months.")
    rows = schedule(D(principal), D(annual_rate), tenure_months, first_due_date)
    total_interest = sum((r.interest for r in rows), D("0"))
    return {"emi": f"{rows[0].emi:.2f}", "total_interest": f"{total_interest:.2f}", "total_payable": f"{D(principal) + total_interest:.2f}",
            "instalments": [r.as_dict() for r in rows[:6]], "last_due_date": rows[-1].due_date.isoformat()}


@router.get("/loans")
async def list_loans(request: Request, q: str | None = None, limit: int = 100, offset: int = 0, user: str = Depends(admin)):
    return await call(clients(request).lms.list_loans(q=q, limit=limit, offset=offset))


@router.post("/loans", status_code=201)
async def create_loan(body: LoanIn, request: Request, user: str = Depends(admin)):
    payload = build(body)
    loan = await call(clients(request).lms.create_loan(payload))
    await audit(request, user, "loan.create", loan["loan_id"], {"customer_id": body.customer_id, "principal": payload["principal"]})
    request.app.state.runtime.invalidate_loans(body.customer_id)
    return loan | {"instalments": len(payload["instalments"])}


CSV_FIELDS = ["customer_id", "product", "purpose", "principal", "annual_rate", "rate_type", "tenure_months", "disbursed_on",
              "first_due_date", "loan_id"]


@router.post("/loans/import")
async def import_loans(request: Request, csv_text: str = Body(..., media_type="text/csv"), user: str = Depends(admin)):
    """CSV with a header row: customer_id, product, purpose, principal, annual_rate, rate_type, tenure_months,
    disbursed_on, first_due_date, loan_id (optional). Each row is validated and saved on its own."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    missing = [f for f in CSV_FIELDS[:-1] if f not in (reader.fieldnames or [])]
    if missing:
        raise ApiError(400, "invalid_request", f"Missing columns: {', '.join(missing)}")
    created, errors = [], []
    for i, row in enumerate(reader, start=2):
        try:
            body = LoanIn(**{k: (v or None) for k, v in row.items() if k in CSV_FIELDS and (v or k != "loan_id")})
            loan = await call(clients(request).lms.create_loan(build(body)))
            created.append(loan["loan_id"])
            request.app.state.runtime.invalidate_loans(body.customer_id)
        except ApiError as e:
            errors.append({"row": i, "error": e.detail["message"]})
        except Exception as e:  # noqa: BLE001  pydantic validation
            errors.append({"row": i, "error": str(e).splitlines()[0][:200]})
    await audit(request, user, "loan.import", None, {"created": len(created), "errors": len(errors)})
    return {"created": created, "errors": errors}


@router.get("/loans/{loan_id}")
async def get_loan(loan_id: str, request: Request, user: str = Depends(admin)):
    """Everything the loan page shows, in one response: terms, position, closure amount today, schedule, payments,
    charges, the customer (masked) with their other loans, and this loan's service requests and promises to pay.
    The service requests and promises come from the CRM; if it is down they are null and the rest still loads."""
    lms, crm = clients(request).lms, clients(request).crm
    loan = await call(lms.get_loan(loan_id))
    cid = loan["customer_id"]
    sched, payments, charges, customer, loans, srs, ptps = await asyncio.gather(
        call(lms.get_schedule(loan_id)), call(lms.get_payments(loan_id)), call(lms.get_charges(loan_id)),
        call(lms.get_customer(cid)), call(lms.list_loans(customer_id=cid)),
        optional(crm.list_service_requests(loan_id=loan_id, limit=20)), optional(crm.list_promises_to_pay(loan_id=loan_id)))
    rows, today = [Row.from_lms(r) for r in sched], clock.today()
    pos = position(rows, today, D(loan["principal"]))
    total_interest = sum((r.interest for r in rows), D("0"))
    return loan | {
        "schedule": sched, "payments": payments, "charges": charges,
        "position": position_json(pos),
        "terms": {"last_due_date": max(rows, key=lambda r: r.n).due_date.isoformat() if rows else None,
                  "total_interest": f"{total_interest:.2f}", "total_payable": f"{D(loan['principal']) + total_interest:.2f}"},
        "closure": foreclosure_quote(loan, rows, charges, today).as_dict(),
        "customer": masked(customer) | {"other_loans": [{k: x[k] for k in ("loan_id", "product", "status", "emi")}
                                                        for x in loans if x["loan_id"] != loan_id]},
        "service_requests": srs["items"] if srs is not None else None,
        "promises_to_pay": ptps["items"] if ptps is not None else None,
    }


class PaymentIn(BaseModel):
    paid_on: date
    amount: str = Field(pattern=r"^\d+(\.\d{1,2})?$")
    mode: str = Field(default="NEFT", pattern=r"^(NACH|UPI|NEFT|IMPS|CASH|CHEQUE)$")
    utr: str | None = None


@router.post("/loans/{loan_id}/payments", status_code=201)
async def record_payment(loan_id: str, body: PaymentIn, request: Request, user: str = Depends(admin)):
    p = await call(clients(request).lms.record_payment(loan_id, body.model_dump(mode="json", exclude_none=True)))
    await audit(request, user, "payment.record", loan_id, {"amount": body.amount, "applied_to_n": p["applied_to_n"]})
    return p


# ---- service requests ---------------------------------------------------------------------------

@router.get("/service-requests")
async def list_srs(request: Request, status: str | None = None, category: str | None = None, customer_id: str | None = None,
                   limit: int = 100, offset: int = 0, user: str = Depends(admin)):
    return await call(clients(request).crm.list_service_requests(status=status, category=category, customer_id=customer_id,
                                                                  limit=limit, offset=offset))


@router.get("/service-requests/{sr_id}")
async def get_sr(sr_id: str, request: Request, user: str = Depends(admin)):
    return await call(clients(request).crm.get_service_request(sr_id))


class SrPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    resolution_note: str | None = None
    priority: str | None = None


@router.patch("/service-requests/{sr_id}")
async def patch_sr(sr_id: str, body: SrPatch, request: Request, user: str = Depends(admin)):
    try:
        sr = await clients(request).crm.patch_service_request(sr_id, body.model_dump(exclude_none=True) | {"actor": f"ops:{user}"})
    except Conflict as e:
        raise ApiError(409, "invalid_transition", str(e)) from e
    except NotFound as e:
        raise not_found("Service request") from e
    await audit(request, user, "service_request.update", sr_id, body.model_dump(exclude_none=True))
    return sr


@router.get("/promises-to-pay")
async def list_ptps(request: Request, customer_id: str | None = None, user: str = Depends(admin)):
    return await call(clients(request).crm.list_promises_to_pay(customer_id=customer_id))


@router.get("/audit")
async def audit_log(request: Request, limit: int = Query(100, le=500), user: str = Depends(admin)):
    async with request.app.state.runtime.sessionmaker() as s:
        rows = (await s.execute(select(AuditLog).order_by(AuditLog.at.desc()).limit(limit))).scalars().all()
    return {"items": [{"at": clock.aware(r.at).isoformat(), "actor": r.actor, "action": r.action, "target": r.target, "detail": r.detail}
                      for r in rows]}
