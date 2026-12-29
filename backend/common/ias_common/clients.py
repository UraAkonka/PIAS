"""HTTP client for synchronous REST commands between services (ADR-004)."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import BaseServiceSettings
from .errors import DomainError, ServiceUnavailable

logger = logging.getLogger("ias.clients")


class InternalClient:
    """Small wrapper that adds the service token, correlation id and timeout."""

    def __init__(self, settings: BaseServiceSettings):
        self.settings = settings

    async def request(
        self,
        method: str,
        base_url: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
        raise_on_status: bool = False,
    ) -> httpx.Response:
        url = base_url.rstrip("/") + path
        hdrs = {
            "X-Internal-Token": self.settings.internal_token,
            "X-Service": self.settings.service_name,
        }
        if idempotency_key:
            hdrs["Idempotency-Key"] = idempotency_key
        if correlation_id:
            hdrs["X-Correlation-ID"] = correlation_id
        if headers:
            hdrs.update(headers)
        try:
            async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds) as client:
                resp = await client.request(method, url, json=json, params=params, headers=hdrs)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable(
                "DEPENDENCY_UNAVAILABLE",
                f"Service unavailable: {url}",
                {"reason": str(exc)},
            ) from exc
        if raise_on_status:
            resp.raise_for_status()
        return resp

    async def get(self, base_url: str, path: str, **kw: Any) -> httpx.Response:
        return await self.request("GET", base_url, path, **kw)

    async def post(self, base_url: str, path: str, **kw: Any) -> httpx.Response:
        return await self.request("POST", base_url, path, **kw)

    async def put(self, base_url: str, path: str, **kw: Any) -> httpx.Response:
        return await self.request("PUT", base_url, path, **kw)

    async def patch(self, base_url: str, path: str, **kw: Any) -> httpx.Response:
        return await self.request("PATCH", base_url, path, **kw)


# keep names importable for tests


def response_error(resp: httpx.Response, default_code: str = "DEPENDENCY_ERROR") -> DomainError:
    """Convert a downstream error response into a DomainError preserving its code."""
    try:
        body = resp.json()
        err = body.get("error", {})
        return DomainError(
            code=err.get("code", default_code),
            message=err.get("message", f"Downstream error {resp.status_code}"),
            http_status=resp.status_code if 400 <= resp.status_code < 500 else 502,
            details=err.get("details", {}),
        )
    except Exception:  # noqa: BLE001
        return DomainError(default_code, f"Downstream error {resp.status_code}", 502)
