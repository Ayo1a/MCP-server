"""
One-step LangChain + MCP server demo.

Same shape as scripts/setup_llamaindex.py and the same reasoning: LangChain
is a Python library for building agents, not a standalone app, so this
script IS the minimal agent - it connects to our MCP server via
mcp_sdk.integrations.langchain.get_langchain_tools() (the one place that
knows how to talk to the server and forward a gated-access demo key - see
src/mcp_sdk/integrations/langchain.py), wraps the tools, builds a small
LangGraph ReAct agent around a Gemini model, and drops you into a simple
chat loop.

Needs from you: a Gemini API key - the SAME free key already used for
Gemini CLI / Goose / LlamaIndex in this project, not a new provider. This
is the model's key, unrelated to the gated-access demo key (free/subscriber)
below - the two are never the same value and are kept in separate variables
throughout this script specifically to avoid the GOOGLE_API_KEY/
GEMINI_API_KEY ambiguity found during manual testing (see
docs/research/findings.md): the Gemini LLM key is always passed explicitly
as google_api_key=, which - traced into google.genai's own source - does
take priority over both ambient env vars for the actual request.
build_agent() also proactively clears GOOGLE_API_KEY/GEMINI_API_KEY from
the environment before constructing the client, purely to silence a
confusing (but functionally harmless) warning the client logs when both
happen to be set.

Gated-access demo key: read from the MCP_DEMO_API_KEY environment variable
(set by `python -m mcp_sdk.launcher` when it runs this script for you) -
free tier if unset. Running this script directly still works with no demo
key at all; you just get the free tier.

Requires (see requirements.txt / pyproject.toml's "langchain" extra):
langchain-mcp-adapters, langgraph, langchain-google-genai.
"""

import asyncio
import getpass
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import create_react_agent

from mcp_sdk.integrations.langchain import get_langchain_tools

MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
# Same model verified working end-to-end with this API key elsewhere in this
# project (Goose, LlamaIndex) - reused here rather than guessing a newer name.
MODEL = "gemini-3.5-flash"


async def build_agent(gemini_api_key: str, demo_api_key: str | None):
    tools = await get_langchain_tools(MCP_SERVER_URL, api_key=demo_api_key)
    # The explicit google_api_key= below always wins over ambient env vars
    # for the actual request (traced into google.genai's own source to
    # confirm this), but if GOOGLE_API_KEY and GEMINI_API_KEY both happen to
    # be set in this shell already, the underlying client still logs a
    # "Both ... set, using GOOGLE_API_KEY" warning from an unrelated
    # internal check - confusing next to a key you just pasted. Clearing
    # them removes that noise with no functional effect.
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    llm = ChatGoogleGenerativeAI(model=MODEL, google_api_key=gemini_api_key)
    return create_react_agent(model=llm, tools=tools)


def _response_text(content: Any) -> str:
    """AIMessage.content is sometimes a plain string and sometimes a list of
    content blocks (observed while testing this script) - printing the list
    directly shows Python repr instead of the model's words, so pull the
    text out of each block when that happens."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(block["text"])
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return str(content)


async def chat_loop(agent) -> None:
    print()
    print("Ready. Type a message (or 'exit' to quit).")
    while True:
        message = input("> ").strip()
        if message.lower() in {"exit", "quit"}:
            break
        if not message:
            continue
        result = await agent.ainvoke({"messages": [{"role": "user", "content": message}]})
        print(_response_text(result["messages"][-1].content))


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
