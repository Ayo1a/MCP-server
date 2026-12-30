"""
One-step LlamaIndex + MCP server demo.

Different shape from the other scripts: LlamaIndex is a Python library for
building agents, not a standalone app - there's nothing to "launch". So this
script IS the minimal agent: it connects to our MCP server via
mcp_sdk.integrations.llamaindex.get_llamaindex_tools() (the one place that
knows how to talk to the server and forward a gated-access demo key - see
src/mcp_sdk/integrations/llamaindex.py), wraps the tools for LlamaIndex,
builds a small agent around them using a Gemini model, and drops you into a
simple chat loop - the same "ready to work immediately" outcome as the
other scripts, just as a small demo app instead of a pre-built one.

Needs from you: a Gemini API key - the SAME free key already used for
Gemini CLI / Goose in this project, not a new provider. This is the
model's key, unrelated to the gated-access demo key (free/subscriber)
below - the two are never the same value and are kept in separate
variables throughout this script specifically to avoid the
GOOGLE_API_KEY/GEMINI_API_KEY ambiguity found during manual testing (see
docs/research/findings.md): the Gemini LLM key is always passed explicitly
as api_key=, which - traced into google.genai's own source - does take
priority over both ambient env vars for the actual request. build_agent()
also proactively clears GOOGLE_API_KEY/GEMINI_API_KEY from the environment
before constructing the client, purely to silence a confusing (but
functionally harmless) warning the client logs when both happen to be set.

Gated-access demo key: read from the MCP_DEMO_API_KEY environment variable
(set by `python -m mcp_sdk.launcher` when it runs this script for you) -
free tier if unset. Running this script directly still works with no demo
key at all; you just get the free tier.

A manual run during development found agent.run(message) can hang
indefinitely for certain prompts against this MCP server - root cause not
confirmed (see docs/research/findings.md, marked as a likely cause only,
not proven). This script adds a 90-second timeout around that call so a
hang becomes a clear, recoverable error instead of a frozen terminal; it
does NOT claim to fix whatever is actually causing the slowness.

Requires (see requirements.txt / pyproject.toml's "llamaindex" extra):
llama-index-core, llama-index-tools-mcp, llama-index-llms-google-genai.
"""

import asyncio
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llama_index.core.agent.workflow import FunctionAgent
from llama_index.llms.google_genai import GoogleGenAI

from mcp_sdk.integrations.llamaindex import get_llamaindex_tools

MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
# Same model verified working end-to-end with this API key for Goose earlier
# in this project - reused here rather than guessing a newer model name.
MODEL = "gemini-3.5-flash"
AGENT_RUN_TIMEOUT_SECONDS = 90


async def build_agent(gemini_api_key: str, demo_api_key: str | None) -> FunctionAgent:
    tools = await get_llamaindex_tools(MCP_SERVER_URL, api_key=demo_api_key)
    # The explicit api_key= below always wins over ambient env vars (traced
    # into google.genai's own source to confirm this), but if GOOGLE_API_KEY
    # and GEMINI_API_KEY both happen to be set in this shell already, the
    # underlying client still logs a "Both ... set, using GOOGLE_API_KEY"
    # warning from an unrelated internal check - confusing next to a key you
    # just pasted. Clearing them removes that noise with no functional
    # effect, since the pasted key is used either way.
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    llm = GoogleGenAI(model=MODEL, api_key=gemini_api_key)
    return FunctionAgent(
        name="internal_system_bridge_agent",
        llm=llm,
        tools=tools,
        system_prompt=(
            "You are a helpful assistant with access to internal company "
            "system tools (status reports, health checks, image metadata, "
            "and gated news articles). Use them when relevant to the "
            "user's question."
        ),
    )


async def chat_loop(agent: FunctionAgent) -> None:
    print()
    print("Ready. Type a message (or 'exit' to quit).")
    while True:
        message = input("> ").strip()
        if message.lower() in {"exit", "quit"}:
            break
        if not message:
            continue
        try:
            response = await asyncio.wait_for(
                agent.run(message), timeout=AGENT_RUN_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            print(
                f"No response after {AGENT_RUN_TIMEOUT_SECONDS}s - agent.run() timed out. "
                "This is a known-flaky call with this server (cause not confirmed, see "
                "docs/research/findings.md); try a simpler message or try again."
            )
            continue
        print(response)


async def main_async() -> None:
    gemini_api_key = getpass.getpass(
        "Paste your Gemini API key (hidden, from Google AI Studio): "
    ).strip()
    if not gemini_api_key:
        print("No key entered - aborting.")
        sys.exit(1)

    demo_api_key = os.environ.get("MCP_DEMO_API_KEY") or None
    if demo_api_key:
        print("Using the gated-access demo key passed by the launcher.")
    else:
        print("No gated-access demo key - subscriber-only articles will read as free-tier.")

    print("Connecting to the MCP server and building the agent...")
    agent = await build_agent(gemini_api_key, demo_api_key)
    await chat_loop(agent)


if __name__ == "__main__":
    asyncio.run(main_async())
