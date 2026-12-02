from __future__ import annotations

from .http import ServiceClient


class CRMClient:
    def __init__(self, http: ServiceClient):
        self.http = http

    async def create_service_request(self, body: dict, idempotency_key: str) -> dict:
        return await self.http.request("POST", "/crm/service-requests", json=body, idempotency_key=idempotency_key)

    async def list_service_requests(self, **params) -> dict:
        return await self.http.request("GET", "/crm/service-requests", params={k: v for k, v in params.items() if v is not None})

    async def get_service_request(self, sr_id: str) -> dict:
        return await self.http.request("GET", f"/crm/service-requests/{sr_id}", route="/crm/service-requests/{id}")

    async def patch_service_request(self, sr_id: str, body: dict) -> dict:
        return await self.http.request("PATCH", f"/crm/service-requests/{sr_id}", route="/crm/service-requests/{id}", json=body)

    async def create_promise_to_pay(self, body: dict, idempotency_key: str) -> dict:
        return await self.http.request("POST", "/crm/promises-to-pay", json=body, idempotency_key=idempotency_key)

    async def list_promises_to_pay(self, **params) -> dict:
        return await self.http.request("GET", "/crm/promises-to-pay", params={k: v for k, v in params.items() if v is not None})

    async def bulk_import(self, body: dict) -> dict:
        return await self.http.request("POST", "/crm/import", json=body)
