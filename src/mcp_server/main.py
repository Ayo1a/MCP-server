import inspect
import json
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx  # library for building http requests in py
from mcp.server.fastmcp import Context, FastMCP  # framework for MCP servers
from mcp.server.transport_security import TransportSecuritySettings

# Path to the config file that defines the server name and every tool it exposes.
# __file__ is src/mcp_server/main.py, so we go up 2 levels to reach the project root, then into config/.
CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "settings.json"

_TYPE_MAP: dict[str, type] = {"string": str, "number": float, "integer": int, "boolean": bool}

# A path-placeholder value this permissive would change the request's target
# instead of just naming a resource - rejected before the URL is ever built,
# rather than trusting percent-encoding alone (quote() does NOT escape "."
# or "..", since dots aren't special to it - only path *resolution* makes
# them dangerous).
_INVALID_PATH_VALUES = {"", ".", ".."}


def load_config() -> dict:
    # Reads settings.json once at startup and parses it into a Python dict.
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def build_url(endpoint_url: str, params: dict[str, object]) -> str:
    """Substitutes `{name}` placeholders in endpoint_url from `params`
    (percent-encoded, after validation); any remaining declared params are
    appended as a percent-encoded query string. Never lets a parameter
    value change the target's host or path structure."""
    remaining = dict(params)

    def _substitute(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in remaining:
            raise ValueError(f"Missing required parameter {name!r}")
        value = str(remaining.pop(name))
        if value in _INVALID_PATH_VALUES or "/" in value or "\\" in value:
            raise ValueError(f"Invalid value for parameter {name!r}: {value!r}")
        return quote(value, safe="")

    url = re.sub(r"\{(\w+)\}", _substitute, endpoint_url)

    query_params = {k: v for k, v in remaining.items() if v is not None}
    if query_params:
        url = f"{url}?{urlencode(query_params)}"
    return url


def _format_result(data: object) -> str:
    """call_endpoint's JSON response can be a dict (most tools), a list
    (search results), or - on an unexpected shape - anything else; this
    never raises, so a surprising response becomes readable text instead
    of crashing the tool call."""
    if isinstance(data, list):
        if not data:
            return "No results."
        return "\n\n".join(_format_result(item) for item in data)
    if isinstance(data, dict):
        if "content" in data:
            return str(data["content"])
        return "\n".join(f"{key}: {value}" for key, value in data.items())
    return str(data)


@dataclass
class AppContext:
    http_client: httpx.AsyncClient


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    """Creates one shared httpx.AsyncClient for the whole server process's
    lifetime - inside the running event loop (FastMCP enters this after its
    own loop is already running), and closes it automatically on shutdown
    (the `async with` block below exits when FastMCP tears the lifespan
    down). This replaced creating a brand-new client per tool call, which
    opened as many simultaneous fresh TCP connections as concurrent calls -
    confirmed to fail under load with httpx.ConnectTimeout at ~20% of
    attempts under 40-way concurrency on this machine (see
    docs/research/test_results/ for the before/after comparison). Because
    each mcp_server process runs exactly one `mcp.run()` call (one event
    loop for its whole life), this client is never reused across different
    event loops - a fresh one is created per process, which is also exactly
    what every test here spawns (a real subprocess per test)."""
    async with httpx.AsyncClient() as client:
        yield AppContext(http_client=client)


async def call_endpoint(url: str, api_key: str | None, client: httpx.AsyncClient) -> str:
    """
    Generic handler shared by every tool: calls the given Core API endpoint
    (forwarding the caller's resolved key, if any) and turns the JSON
    response into plain text the LLM can read. The key is never logged or
    included in any returned text, including error messages - only the
    exception type and (non-key) detail are.

    `client` is the one shared AppContext.http_client (see app_lifespan) -
    it is never constructed with a default X-API-Key header, so every call
    must (and does) pass its own key per-request; cookies are cleared after
    every call so the shared client can never become a side channel
    carrying state from one caller's response into another caller's next
    request.
    """
    headers = {"X-API-Key": api_key} if api_key else {}
    try:
        try:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as e:
            try:
                detail = e.response.json().get("detail", str(e))
            except ValueError:
                detail = str(e)
            detail = detail or "(no further detail)"
            return f"Error communicating with Core API ({type(e).__name__}): {detail}"
        except httpx.HTTPError as e:
            detail = str(e) or "(no further detail)"
            return f"Error communicating with Core API ({type(e).__name__}): {detail}"
    finally:
        client.cookies.clear()

    return _format_result(data)


def _resolve_key(ctx: Context) -> str | None:
    """Streamable-http: the key comes only from *this* call's own X-API-Key
    header - ctx.request_context.request is a contextvars-isolated, real
    per-request Starlette Request, so concurrent connections can never see
    each other's key. A missing header means no key, full stop - this never
    falls back to MCP_API_KEY, which exists only for stdio (exactly one
    caller per stdio process, so an env var is safe there; it would leak
    across connections if used as an HTTP fallback)."""
    request = ctx.request_context.request
    if request is not None:
        return request.headers.get("x-api-key")
    return os.environ.get("MCP_API_KEY")


def make_tool(endpoint_url: str, parameters: list[dict]):
    """
    Factory that builds a tool function bound to one endpoint_url and its
    declared parameters (name/type/description/required from settings.json).
    `tool_fn.__signature__` is set explicitly so FastMCP's schema builder
    (which reads inspect.signature()) sees the right per-tool parameters,
    without needing one hand-written Python function per tool shape.
    """
    param_names = [p["name"] for p in parameters]

    async def tool_fn(ctx: Context, **kwargs: object) -> str:
        api_key = _resolve_key(ctx)
        try:
            url = build_url(endpoint_url, {name: kwargs.get(name) for name in param_names})
        except ValueError as e:
            return f"Invalid input: {e}"
        client = ctx.request_context.lifespan_context.http_client
        return await call_endpoint(url, api_key, client)

    sig_params = [inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Context)]
    for p in parameters:
        py_type = _TYPE_MAP.get(p.get("type", "string"), str)
        required = p.get("required", False)
        sig_params.append(
            inspect.Parameter(
                p["name"],
                inspect.Parameter.KEYWORD_ONLY,
                annotation=py_type if required else (py_type | None),
                default=inspect.Parameter.empty if required else None,
            )
        )
    tool_fn.__signature__ = inspect.Signature(sig_params)
    return tool_fn


# Load the config once at import time.
config = load_config()

# The server's display name (what the AI/client sees) now comes from settings.json
# instead of being a hardcoded string.
#
# host/port only matter when running over HTTP (see MCP_TRANSPORT below) — they're
# ignored for stdio. Default port is 9000, not 8000, since core_api_mock already
# owns 8000.
_host = os.getenv("MCP_HOST", "127.0.0.1")
_port = int(os.getenv("MCP_PORT", "9000"))

# The MCP SDK auto-enables DNS-rebinding protection for loopback hosts, which
# by default only allows a Host header of exactly "127.0.0.1"/"localhost".
# Dockerized clients (e.g. LibreChat) reach us via host.docker.internal
# instead, which gets rejected with 421 unless explicitly allowed here.
mcp = FastMCP(
    config["server_name"],
    host=_host,
    port=_port,
    transport_security=TransportSecuritySettings(
        allowed_hosts=[f"127.0.0.1:{_port}", f"localhost:{_port}", f"host.docker.internal:{_port}"],
    ),
    lifespan=app_lifespan,
)

# Register one MCP tool per entry in settings.json — no hardcoded functions needed.
# To add a new tool in the future: just add an entry to settings.json (with
# "parameters" if it needs any), no code changes here.
for tool_config in config["tools"]:
    fn = make_tool(tool_config["endpoint_url"], tool_config.get("parameters", []))
    # In this FastMCP version, tool() only works as a decorator factory —
    # it must be called first (with name/description) and then applied to fn.
    mcp.tool(name=tool_config["name"], description=tool_config["description"])(fn)

if __name__ == "__main__":
    # Transport is chosen at launch via MCP_TRANSPORT, so this one file can serve
    # every kind of client without code changes:
    #   stdio            (default) -> spawned as a local subprocess, e.g. Claude
    #                                  Desktop or the MCP Inspector.
    #   streamable-http             -> served over HTTP at http://<host>:<port>/mcp,
    #                                  for clients that connect over the network
    #                                  instead of spawning the server themselves.
    transport = os.getenv("MCP_TRANSPORT", "stdio")
    mcp.run(transport=transport)
