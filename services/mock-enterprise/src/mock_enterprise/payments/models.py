from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class PaymentLink(Base):
    __tablename__ = "payment_links"
    link_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    loan_id: Mapped[str] = mapped_column(String(16), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(16))
    amount_paise: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(8), default="open")
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    payment_id: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
