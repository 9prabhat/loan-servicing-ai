"""Payment links, like a gateway's hosted links, plus a mock pay page that records the LMS payment."""

from __future__ import annotations

import html
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..common import ApiError, Session, get_session, money, new_id, not_found, to_paise, today
from ..clock import now as business_now
from ..crm.service import aware
from ..lms import service as lms
from ..lms.schemas import PaymentIn
from .models import PaymentLink

router = APIRouter(tags=["Payments"])
LINK_HOURS = 48


class LinkIn(BaseModel):
    loan_id: str
    customer_id: str | None = None
    amount: str = Field(pattern=r"^\d+(\.\d{1,2})?$")


def link_dict(l: PaymentLink, request: Request) -> dict:
    status = l.status
    if status == "open" and aware(l.expires_at) < business_now():
        status = "expired"
    return {"link_id": l.link_id, "loan_id": l.loan_id, "amount": money(l.amount_paise),
            "expires_at": aware(l.expires_at).isoformat(), "status": status, "payment_id": l.payment_id,
            "url": f"{request.app.state.settings.mock_public_url}/pay/{l.link_id}"}


@router.post("/payments/links")
async def create_link(body: LinkIn, request: Request, s: Session = Depends(get_session),
                      idempotency_key: str | None = Header(None)):
    if not idempotency_key:
        raise ApiError(400, "invalid_request", "Idempotency-Key header is required.")
    await lms.get_loan(s, body.loan_id)
    amount = to_paise(body.amount)
    if amount <= 0:
        raise ApiError(400, "invalid_request", "Amount must be positive.")
    same_key = (await s.execute(select(PaymentLink).where(PaymentLink.idempotency_key == idempotency_key))).scalar_one_or_none()
    if same_key:
        return link_dict(same_key, request) | {"outcome": "replayed"}
    now = business_now()
    open_link = (await s.execute(select(PaymentLink).where(PaymentLink.loan_id == body.loan_id.upper(),
                 PaymentLink.amount_paise == amount, PaymentLink.status == "open"))).scalars().all()
    for l in open_link:
        if aware(l.expires_at) > now:
            return link_dict(l, request) | {"outcome": "existing"}
    l = PaymentLink(link_id=new_id("PL", 10), loan_id=body.loan_id.upper(), customer_id=body.customer_id, amount_paise=amount,
                    expires_at=now + timedelta(hours=LINK_HOURS), status="open", idempotency_key=idempotency_key,
                    created_at=now)
    s.add(l)
    await s.commit()
    return link_dict(l, request) | {"outcome": "created"}


@router.get("/payments/links/{link_id}")
async def get_link(link_id: str, request: Request, s: Session = Depends(get_session)):
    l = await s.get(PaymentLink, link_id)
    if not l:
        raise not_found("Payment link")
    return link_dict(l, request)


PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pay EMI</title><style>body{{font-family:system-ui,sans-serif;background:#f4f6fb;margin:0;padding:24px;color:#14213d}}
.c{{max-width:380px;margin:40px auto;background:#fff;border-radius:14px;padding:24px;box-shadow:0 2px 12px #0001}}
.a{{font-size:32px;font-weight:700;margin:8px 0 4px}} .m{{color:#5b6475;font-size:14px}}
button{{width:100%;padding:14px;border:0;border-radius:10px;background:#1f4fd1;color:#fff;font-size:16px;margin-top:20px;cursor:pointer}}
.ok{{color:#127a3e;font-weight:600}}</style></head><body><div class="c">
<div class="m">Mock payment gateway · loan ending {last4}</div><div class="a">₹{amount}</div><div class="m">{note}</div>{body}
</div></body></html>"""


@router.get("/pay/{link_id}", response_class=HTMLResponse)
async def pay_page(link_id: str, request: Request, s: Session = Depends(get_session)):
    l = await s.get(PaymentLink, link_id)
    if not l:
        return HTMLResponse("<h3>Link not found</h3>", status_code=404)
    d = link_dict(l, request)
    if d["status"] == "paid":
        body, note = '<p class="ok">Paid. Thank you.</p>', "This link has been used."
    elif d["status"] == "expired":
        body, note = "<p>This link has expired.</p>", "Ask the assistant for a new link."
    else:
        body = f'<form method="post" action="/pay/{html.escape(link_id)}"><button>Pay with UPI (mock)</button></form>'
        note = f"Valid until {aware(l.expires_at):%d %b %Y, %H:%M} UTC"
    return PAGE.format(last4=l.loan_id[-4:], amount=d["amount"], note=note, body=body)


@router.post("/pay/{link_id}", response_class=HTMLResponse)
async def pay(link_id: str, request: Request, s: Session = Depends(get_session)):
    l = await s.get(PaymentLink, link_id)
    if not l:
        return HTMLResponse("<h3>Link not found</h3>", status_code=404)
    if l.status == "open" and aware(l.expires_at) > business_now():
        p = await lms.record_payment(s, l.loan_id, PaymentIn(paid_on=today(request), amount=money(l.amount_paise), mode="LINK"))
        l.status, l.payment_id = "paid", p.payment_id
        await s.commit()
    return await pay_page(link_id, request, s)
