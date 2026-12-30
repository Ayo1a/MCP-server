"""
Shared async MCP client used by every integration in this project.

This exists so wire_<client>.py launcher modules (and any future internal
script) call the server through one place instead of each hand-rolling its
own stdio_client/streamablehttp_client + ClientSession setup, as the earlier
scripts/setup_*.py files did independently.

Usage:
    async with McpClient.http("http://127.0.0.1:9000/mcp") as client:
        tools = await client.list_tools()
        result = await client.call_tool("check_core_api_health")

    async with McpClient.stdio(["python", "src/mcp_server/main.py"]) as client:
        ...

Pass api_key=... to either constructor to forward a gated-access demo key
(see mcp_server/main.py's _resolve_key): as an X-API-Key header over
http(), or as the MCP_API_KEY env var over stdio(). Omitting it behaves
exactly as before - the caller is then treated as the "free" tier.
"""

from __future__ import annotations

import contextlib
import os
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

from mcp_sdk.errors import McpConnectionError, ToolNotFoundError


class McpClient:
    """One typed client wrapping either transport mcp_server supports."""

    def __init__(
        self,
        *,
        stdio_command: list[str] | None = None,
        http_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        if bool(stdio_command) == bool(http_url):
            raise ValueError("Specify exactly one of stdio_command or http_url")
        self._stdio_command = stdio_command
        self._http_url = http_url
        self._api_key = api_key
        self._stack = contextlib.AsyncExitStack()
        self._session: ClientSession | None = None

    @classmethod
    def stdio(cls, command: list[str], *, api_key: str | None = None) -> McpClient:
        return cls(stdio_command=command, api_key=api_key)

    @classmethod
    def http(cls, url: str, *, api_key: str | None = None) -> McpClient:
        return cls(http_url=url, api_key=api_key)

    async def __aenter__(self) -> McpClient:
        try:
            if self._stdio_command:
                # mcp_server reads its key from MCP_API_KEY only over stdio
                # (see mcp_server/main.py's _resolve_key) - one caller per
                # stdio process, so an env var is safe here.
                env = {**os.environ, "MCP_API_KEY": self._api_key} if self._api_key else None
                params = StdioServerParameters(
                    command=self._stdio_command[0],
                    args=self._stdio_command[1:],
                    env=env,
                )
                read, write = await self._stack.enter_async_context(stdio_client(params))
            else:
                # Over HTTP, mcp_server reads the key from this specific
                # request's own X-API-Key header - never a shared/global
                # value, so this client's key can never leak to another
                # connection and vice versa.
                headers = {"X-API-Key": self._api_key} if self._api_key else None
                read, write, _get_session_id = await self._stack.enter_async_context(
                    streamablehttp_client(self._http_url, headers=headers)
                )
            self._session = await self._stack.enter_async_context(ClientSession(read, write))
            await self._session.initialize()
        except Exception as e:
            await self._stack.aclose()
            raise McpConnectionError(f"Could not connect to the MCP server: {e}") from e
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._stack.aclose()

    async def list_tools(self) -> list[str]:
        assert self._session is not None, "use 'async with' to connect first"
        result = await self._session.list_tools()
        return [tool.name for tool in result.tools]

    async def call_tool(self, name: str, **kwargs: Any) -> str:
        assert self._session is not None, "use 'async with' to connect first"
        known = await self.list_tools()
        if name not in known:
            raise ToolNotFoundError(f"Tool {name!r} not found. Available: {', '.join(known)}")

        result = await self._session.call_tool(name, arguments=kwargs or None)
        text = "\n".join(block.text for block in result.content if block.type == "text")
        if result.isError:
            raise McpConnectionError(f"Tool {name!r} returned an error: {text}")
        return text
