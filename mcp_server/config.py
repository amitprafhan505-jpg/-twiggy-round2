"""Environment-driven settings for the MCP server process."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class McpSettings:
    api_base_url: str = "http://127.0.0.1:8000"
    host: str = "127.0.0.1"
    port: int = 8001
    request_timeout_seconds: float = 30.0
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @classmethod
    def from_env(cls) -> McpSettings:
        return cls(
            api_base_url=os.getenv("TWIGGY_API_BASE_URL", cls.api_base_url).rstrip("/"),
            host=os.getenv("TWIGGY_MCP_HOST", cls.host),
            port=int(os.getenv("TWIGGY_MCP_PORT", str(cls.port))),
            request_timeout_seconds=float(os.getenv("TWIGGY_MCP_TIMEOUT_SECONDS", str(cls.request_timeout_seconds))),
            cors_origins=os.getenv("TWIGGY_MCP_CORS_ORIGINS", cls.cors_origins),
        )
