"""
Thin adapter: connects to this project's MCP server and returns ready
LlamaIndex tools. scripts/setup_llamaindex.py must only call this function -
no direct MCP client code there - so the connection logic lives in exactly
one place, shared with anything else that wants LlamaIndex tools from this
server later.

`llama-index-core` (and `llama-index-tools-mcp`, `llama-index-llms-google-genai`)
are an optional dependency - not installed by a plain `pip install -e .`.
Import lazily here, so the rest of mcp_sdk works fine without it, and fail
with a clear, actionable message instead of a raw ImportError traceback.
"""

from __future__ import annotations

from typing import Any


async def get_llamaindex_tools(url: str, api_key: str | None = None) -> list[Any]:
    """Returns a list of ready-to-use LlamaIndex FunctionTool instances
    wired to the MCP server at `url`. If api_key is given, it's forwarded
    as an X-API-Key header on every request this connection makes - never
    as a default/global header, just this one connection's own.

    Uses BasicMCPClient directly (not the aget_tools_from_mcp_url
    convenience function) specifically so `headers` can be passed through -
    confirmed in llama-index-tools-mcp==0.4.8 that BasicMCPClient's
    constructor accepts a `headers` dict, forwarded as-is to the
    underlying streamable-http connection.
    """
    try:
        from llama_index.tools.mcp import BasicMCPClient, McpToolSpec
    except ImportError as e:
        raise ImportError(
            "llama-index-core/llama-index-tools-mcp are not installed. Run: "
            'venv\\Scripts\\python.exe -m pip install -e ".[llamaindex]"'
        ) from e

    headers = {"X-API-Key": api_key} if api_key else None
    client = BasicMCPClient(url, headers=headers)
    tool_spec = McpToolSpec(client=client)
    return await tool_spec.to_tool_list_async()
