from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from ..common import ApiError, Session, get_session, not_found, today
from . import service as svc
from .models import Charge, Customer, Loan, Payment
from .schemas import ChargeIn, CustomerIn, CustomerPatch, ImportIn, LoanIn, PaymentIn

router = APIRouter(prefix="/lms", tags=["LMS"])


@router.get("/customers/lookup")
async def lookup(loan_number: str | None = None, mobile: str | None = None, email: str | None = None,
                 s: Session = Depends(get_session)):
    """Identity lookup. Returns the verification fields; only core-backend's identity module calls it."""
    c = await svc.lookup(s, loan_number=loan_number, mobile=mobile, email=email)
    return svc.customer_dict(c, secrets=True)


@router.get("/customers")
async def list_customers(q: str | None = None, limit: int = Query(50, le=500), offset: int = 0,
                         s: Session = Depends(get_session)):
    stmt = select(Customer).order_by(Customer.customer_id)
    count = select(func.count()).select_from(Customer)
    if q:
        stmt, count = stmt.where(svc.search_filter(q)), count.where(svc.search_filter(q))
    rows = (await s.execute(stmt.limit(limit).offset(offset))).scalars().all()
    ids = [c.customer_id for c in rows]
    loans = dict((await s.execute(select(Loan.customer_id, func.count()).where(Loan.customer_id.in_(ids))
                                  .group_by(Loan.customer_id))).all()) if ids else {}
    return {"total": (await s.execute(count)).scalar_one(),
            "items": [svc.customer_dict(c) | {"loan_count": loans.get(c.customer_id, 0)} for c in rows]}


@router.post("/customers", status_code=201)
async def create_customer(body: CustomerIn, s: Session = Depends(get_session)):
    c = await svc.create_customer(s, body)
    await s.commit()
    return svc.customer_dict(c, secrets=True)


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: str, secrets: bool = False, s: Session = Depends(get_session)):
    c = await s.get(Customer, customer_id)
    if not c:
        raise not_found("Customer")
    return svc.customer_dict(c, secrets=secrets)


@router.patch("/customers/{customer_id}")
async def patch_customer(customer_id: str, body: CustomerPatch, s: Session = Depends(get_session)):
    c = await s.get(Customer, customer_id)
    if not c:
        raise not_found("Customer")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    await s.commit()
    return svc.customer_dict(c, secrets=True)


@router.get("/loans")
async def list_loans(customer_id: str | None = None, q: str | None = None, status: str | None = None,
                     limit: int = Query(100, le=500), offset: int = 0, s: Session = Depends(get_session)):
    stmt = select(Loan).order_by(Loan.loan_id)
    count = select(func.count()).select_from(Loan)
    if customer_id:
        stmt, count = stmt.where(Loan.customer_id == customer_id), count.where(Loan.customer_id == customer_id)
    if status:
        stmt, count = stmt.where(Loan.status == status), count.where(Loan.status == status)
    if q:
        cond = func.lower(Loan.loan_id).like(f"%{q.lower()}%")
        stmt, count = stmt.where(cond), count.where(cond)
    rows = (await s.execute(stmt.limit(limit).offset(offset))).scalars().all()
    return {"total": (await s.execute(count)).scalar_one(), "items": [svc.loan_dict(l) for l in rows]}


@router.post("/loans", status_code=201)
async def create_loan(body: LoanIn, s: Session = Depends(get_session)):
    loan = await svc.create_loan(s, body)
    await s.commit()
    return svc.loan_dict(loan)


@router.get("/loans/{loan_id}")
async def get_loan(loan_id: str, s: Session = Depends(get_session)):
    return svc.loan_dict(await svc.get_loan(s, loan_id))


@router.get("/loans/{loan_id}/schedule")
async def get_schedule(loan_id: str, request: Request, s: Session = Depends(get_session)):
    loan = await svc.get_loan(s, loan_id)
    return {"loan_id": loan.loan_id, "as_of": today(request).isoformat(),
            "instalments": await svc.schedule(s, loan.loan_id, today(request))}


@router.get("/loans/{loan_id}/payments")
async def get_payments(loan_id: str, since: date | None = None, s: Session = Depends(get_session)):
    loan = await svc.get_loan(s, loan_id)
    stmt = select(Payment).where(Payment.loan_id == loan.loan_id).order_by(Payment.paid_on.desc())
    if since:
        stmt = stmt.where(Payment.paid_on >= since)
    return {"loan_id": loan.loan_id, "payments": [svc.payment_dict(p) for p in (await s.execute(stmt)).scalars()]}


@router.post("/loans/{loan_id}/payments", status_code=201)
async def post_payment(loan_id: str, body: PaymentIn, s: Session = Depends(get_session)):
    p = await svc.record_payment(s, loan_id, body)
    await s.commit()
    return svc.payment_dict(p)


@router.get("/loans/{loan_id}/charges")
async def get_charges(loan_id: str, s: Session = Depends(get_session)):
    loan = await svc.get_loan(s, loan_id)
    rows = (await s.execute(select(Charge).where(Charge.loan_id == loan.loan_id).order_by(Charge.levied_on))).scalars()
    return {"loan_id": loan.loan_id, "charges": [svc.charge_dict(c) for c in rows]}


@router.post("/loans/{loan_id}/charges", status_code=201)
async def post_charge(loan_id: str, body: ChargeIn, s: Session = Depends(get_session)):
    c = await svc.add_charge(s, loan_id, body)
    await s.commit()
    return svc.charge_dict(c)


@router.post("/import")
async def bulk_import(body: ImportIn, s: Session = Depends(get_session)):
    """Bulk load for the seed. Exempt from injected latency and faults."""
    if body.reset:
        await svc.reset(s)
        await s.flush()
    for c in body.customers:
        await svc.create_customer(s, c)
    await s.flush()
    for l in body.loans:
        await svc.create_loan(s, l)
    await s.flush()
    for p in body.payments:
        try:
            await svc.record_payment(s, p["loan_id"], PaymentIn(**{k: v for k, v in p.items() if k not in ("loan_id", "applied_to_n")}),
                                     applied_to_n=p.get("applied_to_n", -1))
        except ApiError as e:
            raise ApiError(400, "invalid_request", f"payment for {p.get('loan_id')}: {e.detail['message']}") from e
    for c in body.charges:
        await svc.add_charge(s, c["loan_id"], ChargeIn(**{k: v for k, v in c.items() if k != "loan_id"}))
    await s.commit()
    return {"customers": len(body.customers), "loans": len(body.loans), "payments": len(body.payments),
            "charges": len(body.charges)}
