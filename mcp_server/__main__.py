"""Run the Twiggy MCP server.

    python -m mcp_server --transport http    # Streamable HTTP at /mcp (multi-user, per-request Bearer JWT)
    python -m mcp_server --transport stdio   # local development, single user from TWIGGY_USER_JWT
"""

from __future__ import annotations

import argparse
import os
import sys

from mcp_server.config import McpSettings
from mcp_server.server import build_http_app, create_mcp_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcp_server", description="Twiggy MCP server")
    parser.add_argument("--transport", choices=["http", "stdio"], default="http")
    args = parser.parse_args(argv)
    settings = McpSettings.from_env()

    if args.transport == "stdio":
        token = os.getenv("TWIGGY_USER_JWT", "").strip()
        if not token:
            print("TWIGGY_USER_JWT must be set for stdio mode.", file=sys.stderr)
            return 2
        create_mcp_server(settings, mode="stdio", stdio_token=token).run("stdio")
        return 0

    import uvicorn

    server = create_mcp_server(settings, mode="http")
    uvicorn.run(build_http_app(server, settings), host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
