"""Twiggy MCP server: exposes the 8 locked tools over the official Python MCP SDK.

The server holds no database credentials. Every tool forwards the caller's own Bearer JWT
to the Twiggy FastAPI backend, which remains the single source of truth for authentication,
user isolation, dietary/allergen policy, cart, confirmation and order rules.
"""

import sys
from pathlib import Path

# Reuse backend's pure sanitisation helpers (no DB access) when run from the repo root.
_BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if _BACKEND_DIR.is_dir() and str(_BACKEND_DIR) not in sys.path:
    sys.path.append(str(_BACKEND_DIR))

from mcp_server.server import REQUIRED_TOOL_NAMES, build_http_app, create_mcp_server

__all__ = ["REQUIRED_TOOL_NAMES", "build_http_app", "create_mcp_server"]
