"""Pydantic schemas for the server-side agent chat proxy (POST /api/agent/chat)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AgentRole = Literal["user", "agent", "assistant"]


class AgentChatMessage(BaseModel):
    """One turn of client-side conversation history sent to the agent proxy."""

    model_config = ConfigDict(extra="ignore")

    role: AgentRole
    content: str = Field(min_length=1, max_length=4000)


class PendingConfirmation(BaseModel):
    """Last order preview the client saw, used to policy-check place_order calls."""

    model_config = ConfigDict(extra="ignore")

    confirmation_id: str = Field(min_length=1, max_length=64)
    total_inr: str = Field(min_length=1, max_length=16)
    requires_high_value_confirm: bool = False


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messages: list[AgentChatMessage] = Field(min_length=1, max_length=60)
    pending_confirmation: PendingConfirmation | None = None


class AgentToolCallRecord(BaseModel):
    """Audit record of one MCP tool invocation made during the turn."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool
    policy_denied: bool = False
    error: str | None = None
    result: Any | None = None


class AgentChatResponse(BaseModel):
    reply: str
    provider: str = "openai"
    model: str | None = None
    tool_calls: list[AgentToolCallRecord] = Field(default_factory=list)
    usage: dict[str, Any] | None = None
