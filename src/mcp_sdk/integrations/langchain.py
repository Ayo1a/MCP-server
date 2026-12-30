"""
Thin adapter: connects to this project's MCP server and returns ready
LangChain tools. scripts/setup_langchain.py must only call this function -
no direct MCP client code there - so the connection logic lives in exactly
one place, shared with anything else that wants LangChain tools from this
server later.

`langchain-mcp-adapters` (and `langgraph`, `langchain-google-genai`) are an
optional dependency - not installed by a plain `pip install -e .`. Import
it lazily here, so the rest of mcp_sdk works fine without it, and fail with
a clear, actionable message instead of a raw ImportError traceback.
"""

from __future__ import annotations

from typing import Any

SERVER_NAME = "internal-system-bridge"


async def get_langchain_tools(url: str, api_key: str | None = None) -> list[Any]:
    """Returns a list of ready-to-use LangChain BaseTool instances wired to
    the MCP server at `url`. If api_key is given, it's forwarded as an
    X-API-Key header on every request this connection makes - never as a
    default/global header, just this one connection's own."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError as e:
        raise ImportError(
            "langchain-mcp-adapters is not installed. Run: "
            'venv\\Scripts\\python.exe -m pip install -e ".[langchain]"'
        ) from e

    connection: dict[str, Any] = {"url": url, "transport": "streamable_http"}
    if api_key:
        connection["headers"] = {"X-API-Key": api_key}

    client = MultiServerMCPClient({SERVER_NAME: connection})
    return await client.get_tools()
