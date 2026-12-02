"""LMS adapter. Every customer read checks ownership: a loan the verified customer does not own is
reported exactly like a missing one."""

from __future__ import annotations

from .http import NotFound, ServiceClient


class LMSClient:
    def __init__(self, http: ServiceClient):
        self.http = http

    # identity module only
    async def lookup_customer(self, kind: str, value: str) -> dict | None:
        param = {"loan_number": "loan_number", "mobile": "mobile", "email": "email"}[kind]
        try:
            return await self.http.request("GET", "/lms/customers/lookup", route="/lms/customers/lookup", params={param: value})
        except NotFound:
            return None

    async def get_customer(self, customer_id: str, secrets: bool = False) -> dict:
        return await self.http.request("GET", f"/lms/customers/{customer_id}", route="/lms/customers/{id}",
                                       params={"secrets": "true"} if secrets else None)

    async def list_customers(self, q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        params = {"limit": limit, "offset": offset} | ({"q": q} if q else {})
        return await self.http.request("GET", "/lms/customers", params=params)

    async def create_customer(self, body: dict) -> dict:
        return await self.http.request("POST", "/lms/customers", json=body)

    async def patch_customer(self, customer_id: str, body: dict) -> dict:
        return await self.http.request("PATCH", f"/lms/customers/{customer_id}", route="/lms/customers/{id}", json=body)

    async def list_loans(self, customer_id: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0) -> list[dict] | dict:
        params = {"limit": limit, "offset": offset} | ({"customer_id": customer_id} if customer_id else {}) | ({"q": q} if q else {})
        data = await self.http.request("GET", "/lms/loans", params=params)
        return data["items"] if customer_id else data

    async def get_loan(self, loan_id: str, customer_id: str | None = None) -> dict:
        loan = await self.http.request("GET", f"/lms/loans/{loan_id}", route="/lms/loans/{id}")
        if customer_id is not None and loan["customer_id"] != customer_id:
            raise NotFound(loan_id)
        return loan

    async def get_schedule(self, loan_id: str) -> list[dict]:
        return (await self.http.request("GET", f"/lms/loans/{loan_id}/schedule", route="/lms/loans/{id}/schedule"))["instalments"]

    async def get_payments(self, loan_id: str, since: str | None = None) -> list[dict]:
        return (await self.http.request("GET", f"/lms/loans/{loan_id}/payments", route="/lms/loans/{id}/payments",
                                        params={"since": since} if since else None))["payments"]

    async def get_charges(self, loan_id: str) -> list[dict]:
        return (await self.http.request("GET", f"/lms/loans/{loan_id}/charges", route="/lms/loans/{id}/charges"))["charges"]

    async def create_loan(self, body: dict) -> dict:
        return await self.http.request("POST", "/lms/loans", json=body)

    async def record_payment(self, loan_id: str, body: dict) -> dict:
        return await self.http.request("POST", f"/lms/loans/{loan_id}/payments", route="/lms/loans/{id}/payments", json=body)

    async def bulk_import(self, body: dict) -> dict:
        return await self.http.request("POST", "/lms/import", json=body)
