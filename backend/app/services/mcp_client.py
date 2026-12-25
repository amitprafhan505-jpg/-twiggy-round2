"""Minimal async MCP Streamable-HTTP JSON-RPC client used by the server-side agent proxy.

Mirrors the browser client's protocol handling (initialize handshake, session id,
SSE or JSON responses) so the backend executes the exact same eight MCP tools with
the end user's Bearer token forwarded verbatim.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

PROTOCOL_VERSION = "2025-11-25"


class McpClientError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _parse_sse_json(text: str) -> Any:
    data_lines = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
    for line in reversed(data_lines):
        if not line:
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def _extract_result(payload: Any) -> Any:
    """Unwrap a tools/call JSON-RPC result the same way the frontend client does."""
    if not isinstance(payload, dict):
        raise McpClientError("MCP_BAD_RESPONSE", "The MCP server returned an unreadable response.")
    result = payload.get("result")
    if result is None:
        raise McpClientError("MCP_EMPTY_RESPONSE", "The MCP server returned no result.")
    if result.get("isError"):
        text = ""
        for item in result.get("content") or []:
            if item.get("type") == "text":
                text = item.get("text") or ""
                break
        raise McpClientError("MCP_TOOL_ERROR", text or "MCP tool call failed.")
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and "result" in structured:
        return structured["result"]
    if structured is not None:
        return structured
    for item in result.get("content") or []:
        if item.get("type") == "text" and item.get("text"):
            try:
                return json.loads(item["text"])
            except json.JSONDecodeError:
                return item["text"]
    raise McpClientError("MCP_EMPTY_RESULT", "The MCP tool returned no structured result.")


class McpHttpClient:
    """Per-request MCP client bound to one user's Bearer token."""

    def __init__(self, endpoint: str, token: str, timeout_seconds: float = 30.0) -> None:
        self._endpoint = endpoint
        self._token = token
        self._timeout = timeout_seconds
        self._client = httpx.AsyncClient(timeout=timeout_seconds)
        self._session_id: str | None = None
        self._initialized = False
        self._request_id = 0

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    async def _post(self, body: dict[str, Any], expect_response: bool = True) -> dict[str, Any] | None:
        try:
            response = await self._client.post(self._endpoint, headers=self._headers(), json=body)
        except httpx.HTTPError as exc:
            raise McpClientError("MCP_NETWORK_ERROR", "Unable to reach the Twiggy MCP server.") from exc

        session_header = response.headers.get("mcp-session-id")
        if session_header:
            self._session_id = session_header

        if response.status_code == 401:
            raise McpClientError("AUTH_REQUIRED", "The MCP server rejected the user token.", 401)
        if response.status_code >= 400:
            message = f"MCP request failed with status {response.status_code}."
            code = "MCP_HTTP_ERROR"
            try:
                parsed = response.json()
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                err = parsed.get("error")
                if isinstance(err, dict):
                    if err.get("message"):
                        message = str(err["message"])
                    if err.get("code"):
                        code = str(err["code"])
            raise McpClientError(code, message, response.status_code)

        if not expect_response:
            return None

        content_type = response.headers.get("content-type", "")
        text = response.text
        payload: Any = None
        if "text/event-stream" in content_type:
            payload = _parse_sse_json(text)
        elif text:
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = None
        if isinstance(payload, dict) and payload.get("jsonrpc"):
            return payload
        if payload is None and response.status_code == 202:
            return None
        raise McpClientError("MCP_BAD_RESPONSE", "The MCP server returned an unreadable response.")

    async def _initialize(self) -> None:
        if self._initialized:
            return
        self._request_id += 1
        response = await self._post(
            {
                "jsonrpc": "2.0",
                "id": self._request_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "twiggy-agent-proxy", "version": "0.1.0"},
                },
            }
        )
        if response is None or response.get("error"):
            message = (response or {}).get("error", {}).get("message", "MCP initialization failed.")
            raise McpClientError("MCP_INITIALIZE_FAILED", str(message))
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response=False)
        self._initialized = True

    async def list_tools(self) -> list[dict[str, Any]]:
        await self._initialize()
        self._request_id += 1
        response = await self._post({"jsonrpc": "2.0", "id": self._request_id, "method": "tools/list", "params": {}})
        if response is None or response.get("error"):
            message = (response or {}).get("error", {}).get("message", "MCP tools/list failed.")
            raise McpClientError("MCP_LIST_FAILED", str(message))
        tools = ((response.get("result") or {}).get("tools")) or []
        return [t for t in tools if isinstance(t, dict) and t.get("name")]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        await self._initialize()
        self._request_id += 1
        response = await self._post(
            {
                "jsonrpc": "2.0",
                "id": self._request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
        )
        if response is None:
            raise McpClientError("MCP_EMPTY_RESPONSE", "The MCP server returned no response.")
        if response.get("error"):
            raise McpClientError("MCP_TOOL_ERROR", str(response["error"].get("message") or "MCP tool call failed."))
        return _extract_result(response)
