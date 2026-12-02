from datetime import date

from pydantic import BaseModel, Field


class CustomerIn(BaseModel):
    customer_id: str | None = None
    name: str = Field(min_length=2, max_length=120)
    mobile: str = Field(pattern=r"^[6-9]\d{9}$")
    email: str | None = None
    dob: date
    father_name: str = Field(min_length=2, max_length=120)
    city: str | None = None


class CustomerPatch(BaseModel):
    name: str | None = None
    mobile: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")
    email: str | None = None
    dob: date | None = None
    father_name: str | None = None
    city: str | None = None


class InstalmentIn(BaseModel):
    n: int
    due_date: date
    opening: str
    emi: str
    interest: str
    principal: str
    closing: str


class LoanIn(BaseModel):
    loan_id: str = Field(pattern=r"^(HL|PL|AL)-\d{4}-\d{4}$")
    customer_id: str
    product: str = Field(pattern=r"^(HL|PL|AL)$")
    purpose: str = Field(default="personal", pattern=r"^(personal|business)$")
    principal: str
    annual_rate: str
    rate_type: str = Field(pattern=r"^(fixed|floating)$")
    tenure_months: int = Field(gt=0, le=480)
    emi: str
    disbursed_on: date
    first_due_date: date
    status: str = "active"
    instalments: list[InstalmentIn]


class PaymentIn(BaseModel):
    paid_on: date
    amount: str
    mode: str = Field(default="UPI", pattern=r"^(NACH|UPI|NEFT|IMPS|CASH|CHEQUE|LINK)$")
    utr: str | None = None
    payment_id: str | None = None


class ChargeIn(BaseModel):
    id: str | None = None
    kind: str = Field(pattern=r"^(bounce|late_payment|penal)$")
    amount: str
    gst: str = "0"
    levied_on: date
    status: str = Field(default="unpaid", pattern=r"^(unpaid|paid|waived)$")


class ImportIn(BaseModel):
    reset: bool = False
    customers: list[CustomerIn] = []
    loans: list[LoanIn] = []
    payments: list[dict] = []   # {loan_id, paid_on, amount, mode, utr, applied_to_n?}
    charges: list[dict] = []    # {loan_id, kind, amount, gst, levied_on, status}
