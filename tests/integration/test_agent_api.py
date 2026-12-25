"""Integration tests for POST /api/agent/chat.

OpenAI and MCP are faked: _openai_chat is monkeypatched and McpHttpClient is replaced
with an in-memory fake, so these tests verify routing, auth, policy guards and the
tool-calling loop without network access or a real API key.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.services import agent_service
from app.services.mcp_client import McpClientError


def _enable_sqlite_fks(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture()
def agent_engine() -> Generator[Engine, None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(engine, "connect", _enable_sqlite_fks)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def _make_client(engine: Engine, *, with_key: bool) -> TestClient:
    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret=secrets.token_urlsafe(48),
        enable_eval_token=True,
        openai_api_key="sk-test" if with_key else None,
        openai_base_url="http://openai.invalid/v1",
        agent_mcp_url="http://mcp.invalid/mcp",
    )
    app = create_app(settings)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override_get_db() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def _eval_token(client: TestClient) -> str:
    response = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Kolkata", "budget": 1000},
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


class FakeMcp:
    """Stand-in for McpHttpClient recording calls and returning canned results."""

    def __init__(self, results: dict[str, object] | None = None) -> None:
        self.results = results or {}
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    async def list_tools(self):
        return [
            {"name": "search_restaurants", "description": "Search", "inputSchema": {"type": "object"}},
            {"name": "view_cart", "description": "Cart", "inputSchema": {"type": "object"}},
            {"name": "preview_order", "description": "Preview", "inputSchema": {"type": "object"}},
            {"name": "place_order", "description": "Place", "inputSchema": {"type": "object"}},
        ]

    async def call_tool(self, name: str, arguments: dict | None = None):
        self.calls.append((name, arguments or {}))
        if name in self.results:
            value = self.results[name]
            if isinstance(value, Exception):
                raise value
            return value
        return {"ok": True, "tool": name}

    async def aclose(self) -> None:
        self.closed = True


def _chat_script(script: list[dict]):
    """Build a fake _openai_chat that replays scripted assistant messages."""
    calls: list[dict] = []

    async def fake(settings, messages, tools):
        calls.append({"messages": messages, "tools": tools})
        return {"message": script.pop(0), "usage": {"total_tokens": 10}}

    fake.calls = calls  # type: ignore[attr-defined]
    return fake


def _tool_call(name: str, args: dict, call_id: str = "call_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def test_agent_chat_requires_auth(agent_engine: Engine) -> None:
    client = _make_client(agent_engine, with_key=True)
    response = client.post(
        "/api/agent/chat",
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 401


def test_agent_chat_unavailable_without_key(agent_engine: Engine) -> None:
    client = _make_client(agent_engine, with_key=False)
    token = _eval_token(client)
    response = client.post(
        "/api/agent/chat",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AGENT_UNAVAILABLE"


def test_agent_chat_simple_reply_and_tool_call(agent_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(agent_engine, with_key=True)
    token = _eval_token(client)

    fake_mcp = FakeMcp(
        results={
            "search_restaurants": {
                "items": [{"id": 1, "name": "Bowl Hub"}],
                "total": 1,
            }
        }
    )
    monkeypatch.setattr(agent_service, "McpHttpClient", lambda *a, **k: fake_mcp)

    chat = _chat_script(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [_tool_call("search_restaurants", {"city": "Kolkata"})],
            },
            {"role": "assistant", "content": "I found Bowl Hub in Kolkata."},
        ]
    )
    monkeypatch.setattr(agent_service, "_openai_chat", chat)

    response = client.post(
        "/api/agent/chat",
        json={"messages": [{"role": "user", "content": "find restaurants in Kolkata"}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reply"] == "I found Bowl Hub in Kolkata."
    assert body["provider"] == "openai"
    assert body["tool_calls"][0]["name"] == "search_restaurants"
    assert body["tool_calls"][0]["ok"] is True
    assert fake_mcp.calls == [("search_restaurants", {"city": "Kolkata"})]
    assert fake_mcp.closed
    # Tools were advertised to the model from tools/list.
    assert chat.calls[0]["tools"][0]["function"]["name"] == "search_restaurants"


def test_place_order_denied_without_user_approval(agent_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(agent_engine, with_key=True)
    token = _eval_token(client)

    fake_mcp = FakeMcp()
    monkeypatch.setattr(agent_service, "McpHttpClient", lambda *a, **k: fake_mcp)

    chat = _chat_script(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    _tool_call(
                        "place_order",
                        {
                            "confirmation_id": "11111111-1111-1111-1111-111111111111",
                            "user_confirmed": True,
                        },
                    )
                ],
            },
            {"role": "assistant", "content": "Please confirm the order first."},
        ]
    )
    monkeypatch.setattr(agent_service, "_openai_chat", chat)

    response = client.post(
        "/api/agent/chat",
        json={"messages": [{"role": "user", "content": "just order it for me"}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    record = response.json()["tool_calls"][0]
    assert record["name"] == "place_order"
    assert record["policy_denied"] is True
    assert record["ok"] is False
    assert all(name != "place_order" for name, _ in fake_mcp.calls)


def test_place_order_high_value_requires_exact_total(agent_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(agent_engine, with_key=True)
    token = _eval_token(client)

    fake_mcp = FakeMcp(results={"place_order": {"order_number": "TWG-1", "status": "placed"}})
    monkeypatch.setattr(agent_service, "McpHttpClient", lambda *a, **k: fake_mcp)

    preview = {
        "confirmation_id": "22222222-2222-2222-2222-222222222222",
        "total_inr": "2500.00",
        "requires_high_value_confirm": True,
    }
    chat = _chat_script(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    _tool_call(
                        "place_order",
                        {
                            "confirmation_id": preview["confirmation_id"],
                            "user_confirmed": True,
                            "high_value_confirmed": True,
                            "acknowledged_total_inr": "2400.00",
                        },
                    )
                ],
            },
            {"role": "assistant", "content": "The total must match exactly."},
        ]
    )
    monkeypatch.setattr(agent_service, "_openai_chat", chat)

    response = client.post(
        "/api/agent/chat",
        json={
            "messages": [{"role": "user", "content": "2500"}],
            "pending_confirmation": preview,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    record = response.json()["tool_calls"][0]
    assert record["policy_denied"] is True
    assert all(name != "place_order" for name, _ in fake_mcp.calls)


def test_place_order_high_value_success_with_exact_total(agent_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(agent_engine, with_key=True)
    token = _eval_token(client)

    fake_mcp = FakeMcp(results={"place_order": {"order_number": "TWG-2", "status": "placed", "total_inr": "2500.00"}})
    monkeypatch.setattr(agent_service, "McpHttpClient", lambda *a, **k: fake_mcp)

    preview = {
        "confirmation_id": "33333333-3333-3333-3333-333333333333",
        "total_inr": "2500.00",
        "requires_high_value_confirm": True,
    }
    chat = _chat_script(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    _tool_call(
                        "place_order",
                        {
                            "confirmation_id": preview["confirmation_id"],
                            "user_confirmed": True,
                            "high_value_confirmed": True,
                            "acknowledged_total_inr": "2500.00",
                            "delivery_address": "12 Test Street",
                        },
                    )
                ],
            },
            {"role": "assistant", "content": "Order placed."},
        ]
    )
    monkeypatch.setattr(agent_service, "_openai_chat", chat)

    response = client.post(
        "/api/agent/chat",
        json={
            "messages": [{"role": "user", "content": "yes 2500"}],
            "pending_confirmation": preview,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    record = response.json()["tool_calls"][0]
    assert record["ok"] is True
    assert record["policy_denied"] is False
    executed = [args for name, args in fake_mcp.calls if name == "place_order"]
    assert executed and executed[0]["acknowledged_total_inr"] == "2500.00"


def test_mcp_tool_error_is_returned_to_model(agent_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(agent_engine, with_key=True)
    token = _eval_token(client)

    fake_mcp = FakeMcp(results={"view_cart": McpClientError("MCP_TOOL_ERROR", "cart exploded")})
    monkeypatch.setattr(agent_service, "McpHttpClient", lambda *a, **k: fake_mcp)

    chat = _chat_script(
        [
            {"role": "assistant", "content": None, "tool_calls": [_tool_call("view_cart", {})]},
            {"role": "assistant", "content": "Your cart could not be loaded."},
        ]
    )
    monkeypatch.setattr(agent_service, "_openai_chat", chat)

    response = client.post(
        "/api/agent/chat",
        json={"messages": [{"role": "user", "content": "show my cart"}]},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    record = response.json()["tool_calls"][0]
    assert record["ok"] is False
    assert record["error"] == "cart exploded"
