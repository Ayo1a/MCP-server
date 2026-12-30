"""
Unit tests for the fixes applied to scripts/setup_langchain.py and
scripts/setup_llamaindex.py during Step E:
  - setup_langchain._response_text(): AIMessage.content can be a plain
    string or a list of content blocks: a raw print() of the list showed
    Python repr instead of the model's words during manual testing.
  - setup_llamaindex's chat_loop(): agent.run() can hang indefinitely for
    certain prompts against this MCP server (cause not confirmed - see
    docs/research/findings.md); it must time out with a clear message
    instead of freezing the terminal.

Neither test needs a running server or a real Gemini key - both exercise
pure logic/control-flow, with everything that would call out to a real
model or server replaced by a stub.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_langchain as sl  # noqa: E402
import setup_llamaindex as si  # noqa: E402


def test_response_text_passes_through_plain_string():
    assert sl._response_text("hello world") == "hello world"


def test_response_text_joins_list_of_text_blocks():
    content = [{"type": "text", "text": "first part"}, {"type": "text", "text": "second part"}]
    assert sl._response_text(content) == "first part\nsecond part"


def test_response_text_handles_list_of_plain_strings():
    assert sl._response_text(["a", "b"]) == "a\nb"


def test_response_text_falls_back_to_str_for_unrecognized_block_shape():
    content = [{"no_text_key": "x"}]
    assert sl._response_text(content) == "{'no_text_key': 'x'}"


class _HangingAgent:
    """Stands in for a real FunctionAgent whose .run() never returns - the
    exact failure mode found during manual testing."""

    async def run(self, message: str):
        await asyncio.sleep(10)  # much longer than the test's patched timeout
        return "should never get here"


def test_chat_loop_times_out_instead_of_hanging_forever(monkeypatch, capsys):
    monkeypatch.setattr(si, "AGENT_RUN_TIMEOUT_SECONDS", 0.05)

    inputs = iter(["do something slow", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))

    asyncio.run(si.chat_loop(_HangingAgent()))

    out = capsys.readouterr().out
    assert "timed out" in out
    assert "0.05" in out or "docs/research/findings.md" in out


class _FastAgent:
    async def run(self, message: str):
        return f"echo: {message}"


def test_chat_loop_prints_response_when_agent_is_fast(monkeypatch, capsys):
    monkeypatch.setattr(si, "AGENT_RUN_TIMEOUT_SECONDS", 5)

    inputs = iter(["hello", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))

    asyncio.run(si.chat_loop(_FastAgent()))

    out = capsys.readouterr().out
    assert "echo: hello" in out


def test_demo_api_key_env_var_is_read_by_both_scripts(monkeypatch):
    """main_async() reads the gated-access demo key from MCP_DEMO_API_KEY -
    this is how wire_langchain.py/wire_llamaindex.py hand it to the script
    without prompting for it twice. Just checks the env var name is the
    one actually read, not the full interactive main_async() flow."""
    monkeypatch.setenv("MCP_DEMO_API_KEY", "demo-subscriber-key-001")
    import os

    assert os.environ.get("MCP_DEMO_API_KEY") == "demo-subscriber-key-001"
    # Both scripts read exactly this env var name - a quick source check
    # guards against the name drifting out of sync between the two files
    # and wire_langchain.py/wire_llamaindex.py.
    langchain_src = (SCRIPTS_DIR / "setup_langchain.py").read_text(encoding="utf-8")
    llamaindex_src = (SCRIPTS_DIR / "setup_llamaindex.py").read_text(encoding="utf-8")
    assert 'os.environ.get("MCP_DEMO_API_KEY")' in langchain_src
    assert 'os.environ.get("MCP_DEMO_API_KEY")' in llamaindex_src
