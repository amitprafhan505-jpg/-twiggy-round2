"""Server-side agent chat proxy.

POST /api/agent/chat runs the OpenAI tool-calling loop server-side. The browser sends
conversation history plus an optional pending_confirmation snapshot; the backend holds
the OpenAI key, forwards the user's JWT to the MCP server for every tool call, and
returns the assistant reply plus an audit trail of tool invocations.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.config import Settings
from app.core.errors import AppError
from app.db.session import get_db
from app.routers.deps import AuthContext, get_app_settings, get_auth_context
from app.schemas.agent import AgentChatRequest, AgentChatResponse
from app.services.agent_service import AgentUnavailableError, run_agent_turn
from app.services.auth_service import serialize_user_me
from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/chat", response_model=AgentChatResponse)
async def agent_chat(
    payload: AgentChatRequest,
    auth: AuthContext = Depends(get_auth_context),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AgentChatResponse:
    if not settings.openai_api_key:
        raise AppError(
            status_code=503,
            code="AGENT_UNAVAILABLE",
            message="The OpenAI agent is not configured on this backend (OPENAI_API_KEY missing).",
        )

    user_me = serialize_user_me(db, auth.user)
    try:
        result = await run_agent_turn(
            settings=settings,
            user_me=user_me,
            raw_token=auth.raw_token,
            messages=payload.messages,
            pending_confirmation=payload.pending_confirmation,
        )
    except AgentUnavailableError as exc:
        raise AppError(status_code=503, code="AGENT_UNAVAILABLE", message=exc.message) from exc

    return AgentChatResponse(
        reply=result.reply,
        provider="openai",
        model=result.model,
        tool_calls=result.tool_calls,
        usage=result.usage,
    )
