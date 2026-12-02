"""LMS behaviour: identity lookup, loan reads with derived instalment status, payment application."""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..common import ApiError, money, new_id, not_found, rate_str, to_bps, to_paise
from .models import Charge, Customer, Instalment, Loan, Payment
from .schemas import ChargeIn, CustomerIn, LoanIn, PaymentIn


def customer_dict(c: Customer, *, secrets: bool = False) -> dict:
    d = {"customer_id": c.customer_id, "name": c.name, "mobile": c.mobile, "email": c.email, "city": c.city}
    if secrets:  # date of birth and father's name: only the identity lookup and admin detail return them
        d |= {"dob": c.dob.isoformat(), "father_name": c.father_name}
    return d


def loan_dict(l: Loan) -> dict:
    return {
        "loan_id": l.loan_id, "customer_id": l.customer_id, "product": l.product, "purpose": l.purpose,
        "principal": money(l.principal_paise), "annual_rate": rate_str(l.annual_rate_bps), "rate_type": l.rate_type,
        "tenure_months": l.tenure_months, "emi": money(l.emi_paise), "disbursed_on": l.disbursed_on.isoformat(),
        "first_due_date": l.first_due_date.isoformat(), "status": l.status,
    }


async def lookup(s: AsyncSession, *, loan_number: str | None, mobile: str | None, email: str | None) -> Customer:
    if loan_number:
        loan = await s.get(Loan, loan_number.upper())
        c = await s.get(Customer, loan.customer_id) if loan else None
    elif mobile:
        c = (await s.execute(select(Customer).where(Customer.mobile == mobile))).scalar_one_or_none()
    elif email:
        c = (await s.execute(select(Customer).where(func.lower(Customer.email) == email.lower()))).scalar_one_or_none()
    else:
        raise ApiError(400, "invalid_request", "Give one of loan_number, mobile or email.")
    if not c:
        raise not_found("Customer")
    return c


async def next_customer_id(s: AsyncSession) -> str:
    n = (await s.execute(select(func.count()).select_from(Customer))).scalar_one()
    while True:
        n += 1
        cid = f"C{n:04d}"
        if not await s.get(Customer, cid):
            return cid


async def create_customer(s: AsyncSession, body: CustomerIn) -> Customer:
    if (await s.execute(select(Customer).where(Customer.mobile == body.mobile))).scalar_one_or_none():
        raise ApiError(409, "conflict", "A customer with this mobile already exists.")
    c = Customer(customer_id=body.customer_id or await next_customer_id(s), name=body.name, mobile=body.mobile,
                 email=body.email, dob=body.dob, father_name=body.father_name, city=body.city)
    s.add(c)
    return c


async def create_loan(s: AsyncSession, body: LoanIn) -> Loan:
    if await s.get(Loan, body.loan_id):
        raise ApiError(409, "conflict", "Loan number already exists.")
    if not await s.get(Customer, body.customer_id):
        raise not_found("Customer")
    if len(body.instalments) == 0:
        raise ApiError(400, "invalid_request", "A loan needs its instalment schedule.")
    loan = Loan(loan_id=body.loan_id, customer_id=body.customer_id, product=body.product, purpose=body.purpose,
                principal_paise=to_paise(body.principal), annual_rate_bps=to_bps(body.annual_rate), rate_type=body.rate_type,
                tenure_months=body.tenure_months, emi_paise=to_paise(body.emi), disbursed_on=body.disbursed_on,
                first_due_date=body.first_due_date, status=body.status)
    s.add(loan)
    await s.flush()          # parent row first: Postgres enforces the instalments foreign key
    for i in body.instalments:
        s.add(Instalment(loan_id=body.loan_id, n=i.n, due_date=i.due_date, opening_paise=to_paise(i.opening),
                         emi_paise=to_paise(i.emi), interest_paise=to_paise(i.interest),
                         principal_paise=to_paise(i.principal), closing_paise=to_paise(i.closing)))
    return loan


async def get_loan(s: AsyncSession, loan_id: str) -> Loan:
    loan = await s.get(Loan, loan_id.upper())
    if not loan:
        raise not_found("Loan")
    return loan


async def schedule(s: AsyncSession, loan_id: str, today: date) -> list[dict]:
    rows = (await s.execute(select(Instalment).where(Instalment.loan_id == loan_id).order_by(Instalment.n))).scalars().all()
    pays = (await s.execute(select(Payment).where(Payment.loan_id == loan_id, Payment.applied_to_n.is_not(None)))).scalars().all()
    paid_on = {p.applied_to_n: p.paid_on for p in pays}
    out = []
    for r in rows:
        status = "paid" if r.n in paid_on else ("overdue" if r.due_date < today else "due")
        out.append({"n": r.n, "due_date": r.due_date.isoformat(), "opening": money(r.opening_paise), "emi": money(r.emi_paise),
                    "interest": money(r.interest_paise), "principal": money(r.principal_paise),
                    "closing": money(r.closing_paise), "status": status,
                    "paid_on": paid_on[r.n].isoformat() if r.n in paid_on else None})
    return out


def payment_dict(p: Payment) -> dict:
    return {"payment_id": p.payment_id, "loan_id": p.loan_id, "paid_on": p.paid_on.isoformat(), "amount": money(p.amount_paise),
            "mode": p.mode, "utr": p.utr, "applied_to_n": p.applied_to_n}


def charge_dict(c: Charge) -> dict:
    return {"id": c.id, "loan_id": c.loan_id, "kind": c.kind, "amount": money(c.amount_paise), "gst": money(c.gst_paise),
            "levied_on": c.levied_on.isoformat(), "status": c.status}


async def record_payment(s: AsyncSession, loan_id: str, body: PaymentIn, applied_to_n: int | None = -1) -> Payment:
    """Apply to the oldest unpaid instalment when the amount covers its EMI; otherwise keep as a part payment."""
    loan = await get_loan(s, loan_id)
    amount = to_paise(body.amount)
    if amount <= 0:
        raise ApiError(400, "invalid_request", "Amount must be positive.")
    if applied_to_n == -1:
        applied = (await s.execute(select(Payment.applied_to_n).where(Payment.loan_id == loan.loan_id,
                                                                       Payment.applied_to_n.is_not(None)))).scalars().all()
        nxt = (await s.execute(select(Instalment).where(Instalment.loan_id == loan.loan_id,
                                                        Instalment.n.not_in(applied or [-1]))
                               .order_by(Instalment.n).limit(1))).scalar_one_or_none()
        applied_to_n = nxt.n if nxt and amount >= nxt.emi_paise else None
    p = Payment(payment_id=body.payment_id or new_id("PAY", 10), loan_id=loan.loan_id, paid_on=body.paid_on,
                amount_paise=amount, mode=body.mode, utr=body.utr or new_id("UTR", 12), applied_to_n=applied_to_n)
    s.add(p)
    return p


async def add_charge(s: AsyncSession, loan_id: str, body: ChargeIn) -> Charge:
    await get_loan(s, loan_id)
    c = Charge(id=body.id or new_id("CHG", 10), loan_id=loan_id.upper(), kind=body.kind, amount_paise=to_paise(body.amount),
               gst_paise=to_paise(body.gst), levied_on=body.levied_on, status=body.status)
    s.add(c)
    return c


async def reset(s: AsyncSession) -> None:
    for model in (Payment, Charge, Instalment, Loan, Customer):
        await s.execute(delete(model))


def search_filter(q: str):
    like = f"%{q.lower()}%"
    return or_(func.lower(Customer.name).like(like), Customer.mobile.like(like), func.lower(Customer.email).like(like),
               func.lower(Customer.customer_id).like(like))
