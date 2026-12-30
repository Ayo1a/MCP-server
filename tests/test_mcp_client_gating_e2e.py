"""
Real end-to-end tests: starts actual core_api_mock + mcp_server
subprocess(es) and drives them through McpClient (not mocks). Covers the
full request path for both transports - free key, subscriber key, no key,
unknown key - plus the two correctness properties that matter most for a
gated-access demo: a missing X-API-Key header over HTTP never falls back to
the server's own MCP_API_KEY env var, and two concurrent connections using
different keys never see each other's result.

Uses ports 8000/9000 - core_api_mock's and mcp_server's own defaults, since
config/settings.json's tool endpoint URLs are not otherwise configurable.
If either port is already in use (e.g. a dev server is running), these
tests are skipped rather than failing confusingly.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

from mcp_sdk.client import McpClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
MCP_SERVER_PORT = 9000
MCP_SERVER_URL = f"http://127.0.0.1:{MCP_SERVER_PORT}/mcp"

FREE_ARTICLE_ID = "art-001"
SUBSCRIBER_ARTICLE_ID = "art-003"
SUBSCRIBER_KEY = "demo-subscriber-key-001"
FREE_KEY = "demo-free-key-001"


def _port_open(port: int, timeout: float = 0.2) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _wait_for_port(port: int, attempts: int = 50) -> None:
    for _ in range(attempts):
        if _port_open(port):
            return
        time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open in time for the e2e test servers")


def _stop(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="module")
def live_servers():
    if _port_open(CORE_API_PORT) or _port_open(MCP_SERVER_PORT):
        pytest.skip(
            f"port {CORE_API_PORT} or {MCP_SERVER_PORT} already in use - skipping real "
            "end-to-end tests to avoid colliding with an already-running server"
        )

    core_api = subprocess.Popen(
        [
            str(VENV_PYTHON),
            "-m",
            "uvicorn",
            "src.core_api_mock.main:app",
            "--app-dir",
            str(PROJECT_ROOT),
            "--port",
            str(CORE_API_PORT),
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    mcp_server = subprocess.Popen(
        [str(VENV_PYTHON), "src/mcp_server/main.py"],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "MCP_TRANSPORT": "streamable-http"},
    )
    try:
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(MCP_SERVER_PORT)
        yield
    finally:
        _stop(mcp_server)
        _stop(core_api)


@pytest.fixture(scope="module")
def mcp_server_with_env_key(live_servers):
    """A second mcp_server instance, different port, started WITH
    MCP_API_KEY set to the subscriber key in its own process environment -
    to prove that variable is never used as a fallback for an HTTP caller's
    missing header."""
    port = 9001
    if _port_open(port):
        pytest.skip(f"port {port} already in use")
    proc = subprocess.Popen(
        [str(VENV_PYTHON), "src/mcp_server/main.py"],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={
            **os.environ,
            "MCP_TRANSPORT": "streamable-http",
            "MCP_PORT": str(port),
            "MCP_API_KEY": SUBSCRIBER_KEY,
        },
    )
    try:
        _wait_for_port(port)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        _stop(proc)


async def _get_article_http(api_key: str | None, article_id: str) -> str:
    async with McpClient.http(MCP_SERVER_URL, api_key=api_key) as client:
        return await client.call_tool("get_article", id=article_id)


def test_http_free_key_restricted_on_subscriber_article(live_servers):
    result = asyncio.run(_get_article_http(FREE_KEY, SUBSCRIBER_ARTICLE_ID))
    assert "subscription required" in result
    assert "caller_tier: free" in result
    assert "key_status: valid" in result  # FREE_KEY is a recognized demo key
    assert "LEAK-MARKER" not in result


def test_http_subscriber_key_gets_full_content_with_marker(live_servers):
    result = asyncio.run(_get_article_http(SUBSCRIBER_KEY, SUBSCRIBER_ARTICLE_ID))
    assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in result
    assert "caller_tier: subscriber" in result
    assert "key_status: valid" in result


def test_http_no_key_is_treated_as_free(live_servers):
    result = asyncio.run(_get_article_http(None, SUBSCRIBER_ARTICLE_ID))
    assert "subscription required" in result
    assert "key_status: none" in result
    assert "LEAK-MARKER" not in result


def test_http_unknown_key_is_treated_as_free(live_servers):
    result = asyncio.run(_get_article_http("not-a-real-key", SUBSCRIBER_ARTICLE_ID))
    assert "subscription required" in result
    assert "key_status: unknown" in result
    assert "LEAK-MARKER" not in result


def test_http_free_article_full_content_regardless_of_key(live_servers):
    result = asyncio.run(_get_article_http(None, FREE_ARTICLE_ID))
    assert "caller_tier: free" in result
    assert "body:" in result  # full content, including body, for a free article
    assert "Northbridge" in result  # the real free article's title text came through


def test_stdio_subscriber_key_gets_full_content(live_servers):
    async def run() -> str:
        async with McpClient.stdio(
            [str(VENV_PYTHON), "src/mcp_server/main.py"], api_key=SUBSCRIBER_KEY
        ) as client:
            return await client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID)

    result = asyncio.run(run())
    assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in result
    assert "caller_tier: subscriber" in result


def test_stdio_no_key_is_treated_as_free(live_servers):
    async def run() -> str:
        async with McpClient.stdio([str(VENV_PYTHON), "src/mcp_server/main.py"]) as client:
            return await client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID)

    result = asyncio.run(run())
    assert "subscription required" in result
    assert "LEAK-MARKER" not in result


def test_http_extra_argument_never_changes_tier_even_with_the_real_subscriber_key(live_servers):
    """Regression test for a real manual run (docs/research/findings.md #9b):
    Goose, connected with the free key, invented an undeclared tool
    argument (`subscriber_key: sub_12345`) hoping it might unlock more
    content - it didn't, because get_article's only declared parameter is
    `id` (see mcp_server/main.py's make_tool()/build_url(), which only ever
    reads the parameters the tool declares). This goes one step further
    than that real run: the connection's own key is FREE_KEY, and the
    extra argument's value is the REAL subscriber demo key itself - tier
    must still come only from the connection's X-API-Key header, never
    from any tool argument, no matter how convincing its name or value."""

    async def run() -> str:
        async with McpClient.http(MCP_SERVER_URL, api_key=FREE_KEY) as client:
            return await client.call_tool(
                "get_article", id=SUBSCRIBER_ARTICLE_ID, subscriber_key=SUBSCRIBER_KEY
            )

    result = asyncio.run(run())
    assert "subscription required" in result
    assert "caller_tier: free" in result
    assert "LEAK-MARKER" not in result


def test_http_missing_header_never_falls_back_to_server_env_var(mcp_server_with_env_key):
    """The server process itself has MCP_API_KEY set to the subscriber key,
    but an HTTP caller sending no X-API-Key header at all must still be
    treated as free - that env var is for stdio only (mcp_server/main.py's
    _resolve_key), never a fallback for a missing HTTP header."""

    async def run() -> str:
        async with McpClient.http(mcp_server_with_env_key) as client:  # no api_key passed
            return await client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID)

    result = asyncio.run(run())
    assert "subscription required" in result
    assert "LEAK-MARKER" not in result


def test_two_connections_with_different_keys_never_cross_over(live_servers):
    """Two McpClient connections, one per demo key, each firing many
    parallel calls at the same time - the direct test that one connection's
    key can never be used to answer another connection's request."""

    async def many_calls(api_key: str, n: int = 20) -> list[str]:
        async with McpClient.http(MCP_SERVER_URL, api_key=api_key) as client:
            return await asyncio.gather(
                *(client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID) for _ in range(n))
            )

    async def run():
        return await asyncio.gather(many_calls(FREE_KEY), many_calls(SUBSCRIBER_KEY))

    free_results, subscriber_results = asyncio.run(run())

    assert len(free_results) == 20
    assert len(subscriber_results) == 20
    for result in free_results:
        assert "subscription required" in result
        assert "LEAK-MARKER" not in result
    for result in subscriber_results:
        assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in result
