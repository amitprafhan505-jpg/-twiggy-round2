"""Thin async client for the Twiggy REST API. Forwards exactly the caller's Bearer token."""

from __future__ import annotations

from typing import Any

import httpx
from mcp.server.fastmcp.exceptions import ToolError


class BackendError(ToolError):
    def __init__(self, status_code: int, code: str, message: str, details: Any = None) -> None:
        self.status_code = status_code
        self.code = code
        self.details = details
        text = f"{code} (HTTP {status_code}): {message}"
        if details:
            text += f" details={details}"
        super().__init__(text)


class BackendClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout
        self._transport = transport

    async def request(
        self,
        method: str,
        path: str,
        *,
        token: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        async with httpx.AsyncClient(
            base_url=self._base_url, timeout=self._timeout, transport=self._transport
        ) as client:
            try:
                resp = await client.request(
                    method,
                    path,
                    params=clean_params,
                    json=json,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.HTTPError as exc:
                raise BackendError(503, "BACKEND_UNAVAILABLE", f"Twiggy API request failed: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            raise BackendError(
                resp.status_code,
                str(err.get("code") or "BACKEND_ERROR"),
                str(err.get("message") or "Twiggy API returned an error."),
                err.get("details"),
            )
        return resp.json()
