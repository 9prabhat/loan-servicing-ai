from __future__ import annotations

from .http import ServiceClient


class PaymentsClient:
    def __init__(self, http: ServiceClient):
        self.http = http

    async def create_link(self, loan_id: str, customer_id: str, amount: str, idempotency_key: str) -> dict:
        return await self.http.request("POST", "/payments/links", json={"loan_id": loan_id, "customer_id": customer_id,
                                                                         "amount": amount}, idempotency_key=idempotency_key)
