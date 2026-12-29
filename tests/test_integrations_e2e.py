"""
Real end-to-end tests for mcp_sdk/integrations/{langchain,llamaindex}.py -
starts the actual core_api_mock + mcp_server subprocesses (same fixture
shape as test_mcp_client_gating_e2e.py) and drives the two adapters
against them for real, rather than mocking langchain-mcp-adapters or
llama-index-tools-mcp. Covers: tool count/names, and the same
free-vs-subscriber-key gating property the other e2e tests check, this
time through each library's own tool-call interface instead of McpClient.

Plain sync test functions wrapping asyncio.run(), matching this project's
existing style (test_mcp_client_gating_e2e.py) rather than pytest.mark.asyncio
- pytest-asyncio isn't one of this project's dependencies.

Skipped (not failed) if port 8000 or 9000 is already in use, same policy as
the other e2e file.
"""

from __future__ import annotations

import asyncio
import builtins
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
MCP_SERVER_PORT = 9000
MCP_SERVER_URL = f"http://127.0.0.1:{MCP_SERVER_PORT}/mcp"

SUBSCRIBER_ARTICLE_ID = "art-003"
SUBSCRIBER_KEY = "demo-subscriber-key-001"
EXPECTED_TOOL_NAMES = {
    "check_core_api_health",
    "fetch_system_image_metadata",
    "fetch_system_text_report",
    "get_article",
    "search_articles",
}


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
    raise RuntimeError(f"port {port} did not open in time for the integrations e2e test servers")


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
            "integrations end-to-end tests to avoid colliding with an already-running server"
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


def test_langchain_lists_all_five_tools(live_servers):
    from mcp_sdk.integrations.langchain import get_langchain_tools

    tools = asyncio.run(get_langchain_tools(MCP_SERVER_URL))
    assert {t.name for t in tools} == EXPECTED_TOOL_NAMES


def test_langchain_no_key_sees_free_tier_only(live_servers):
    from mcp_sdk.integrations.langchain import get_langchain_tools

    async def run():
        tools = await get_langchain_tools(MCP_SERVER_URL)
        get_article = next(t for t in tools if t.name == "get_article")
        return await get_article.ainvoke({"id": SUBSCRIBER_ARTICLE_ID})

    result = asyncio.run(run())
    assert "LEAK-MARKER" not in str(result)


def test_langchain_subscriber_key_unlocks_full_body(live_servers):
    from mcp_sdk.integrations.langchain import get_langchain_tools

    async def run():
        tools = await get_langchain_tools(MCP_SERVER_URL, api_key=SUBSCRIBER_KEY)
        get_article = next(t for t in tools if t.name == "get_article")
        return await get_article.ainvoke({"id": SUBSCRIBER_ARTICLE_ID})

    result = asyncio.run(run())
    assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in str(result)


def test_llamaindex_lists_all_five_tools(live_servers):
    from mcp_sdk.integrations.llamaindex import get_llamaindex_tools

    tools = asyncio.run(get_llamaindex_tools(MCP_SERVER_URL))
    assert {t.metadata.name for t in tools} == EXPECTED_TOOL_NAMES


def test_llamaindex_no_key_sees_free_tier_only(live_servers):
    from mcp_sdk.integrations.llamaindex import get_llamaindex_tools

    async def run():
        tools = await get_llamaindex_tools(MCP_SERVER_URL)
        get_article = next(t for t in tools if t.metadata.name == "get_article")
        return await get_article.acall(id=SUBSCRIBER_ARTICLE_ID)

    result = asyncio.run(run())
    assert "LEAK-MARKER" not in str(result)


def test_llamaindex_subscriber_key_unlocks_full_body(live_servers):
    from mcp_sdk.integrations.llamaindex import get_llamaindex_tools

    async def run():
        tools = await get_llamaindex_tools(MCP_SERVER_URL, api_key=SUBSCRIBER_KEY)
        get_article = next(t for t in tools if t.metadata.name == "get_article")
        return await get_article.acall(id=SUBSCRIBER_ARTICLE_ID)

    result = asyncio.run(run())
    assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in str(result)


def test_langchain_missing_dependency_raises_clear_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "langchain_mcp_adapters" or name.startswith("langchain_mcp_adapters."):
            raise ImportError("No module named 'langchain_mcp_adapters' (faked for this test)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    from mcp_sdk.integrations.langchain import get_langchain_tools

    with pytest.raises(ImportError, match="langchain-mcp-adapters"):
        asyncio.run(get_langchain_tools(MCP_SERVER_URL))


def test_llamaindex_missing_dependency_raises_clear_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "llama_index.tools.mcp" or name.startswith("llama_index.tools.mcp."):
            raise ImportError("No module named 'llama_index.tools.mcp' (faked for this test)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    from mcp_sdk.integrations.llamaindex import get_llamaindex_tools

    with pytest.raises(ImportError, match="llama-index"):
        asyncio.run(get_llamaindex_tools(MCP_SERVER_URL))
