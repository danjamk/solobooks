"""MCP server entry. Run: uv run python -m app.mcp_server

Exposes solobooks tools over stdio, for use from Claude Code or Claude
Desktop. Register in your Claude Code config.
"""

from __future__ import annotations

import asyncio

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from . import mcp_tools
from .config import settings

_name = "solobooks-dev" if settings.is_dev else "solobooks"

server: Server = Server(_name)


@server.list_tools()
async def list_tools() -> list[Tool]:
    return mcp_tools.TOOL_DEFS


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    result = await mcp_tools.dispatch(name, arguments or {})
    return [TextContent(type="text", text=result)]


async def main() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
