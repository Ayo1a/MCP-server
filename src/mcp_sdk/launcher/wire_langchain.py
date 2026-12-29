"""
LangChain connection to this project's MCP server.

Different shape from the other wire_<client>.py modules: LangChain isn't an
installed application with a config file to write - it's a Python library,
and scripts/setup_langchain.py already IS the minimal agent built from it
(via mcp_sdk.integrations.langchain.get_langchain_tools()). So this
module's job is: confirm core_api_mock and mcp_server are already up (same
reasoning as wire_n8n.py - this launcher never backgrounds those two
long-running services itself, to avoid leaving orphaned processes once this
script exits), then run the chat script in the foreground, forwarding the
chosen gated-access demo key via the MCP_DEMO_API_KEY environment variable
so the script doesn't need to ask for it again. Running the script in the
foreground (not backgrounded) is safe here specifically because it's a
short interactive chat loop that exits on its own when the user types
'exit' - unlike core_api_mock/mcp_server, there's nothing left running
once this call returns.

Always offered (see detect.ALWAYS_OFFERED) - detect_langchain() just
confirms the optional "langchain" dependency group is installed.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

from mcp_sdk.launcher.detect import detect_langchain

PROJECT_ROOT = Path(__file__).resolve().parents[3]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
SETUP_SCRIPT = PROJECT_ROOT / "scripts" / "setup_langchain.py"
CORE_API_MOCK_HOST_PORT = ("127.0.0.1", 8000)
MCP_SERVER_HOST_PORT = ("127.0.0.1", 9000)
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"


def _port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("LangChain + internal-system-bridge setup")
    print("-------------------------------------")

    detection = detect_langchain()
    if not detection.installed:
        print(f"Can't set up LangChain: {detection.detail}")
        sys.exit(1)

    if not VENV_PYTHON.exists():
        print(f"Expected a venv at {VENV_PYTHON}, but it doesn't exist.")
        print('Create it first, e.g.: python -m venv venv ; venv\\Scripts\\python.exe -m pip install -e ".[langchain]"')
        sys.exit(1)

    core_api_up = _port_open(*CORE_API_MOCK_HOST_PORT)
    mcp_server_up = _port_open(*MCP_SERVER_HOST_PORT)

    print()
    print("Status of the two servers this needs (each stays in its own terminal):")
    print(f"  [{'up  ' if core_api_up else 'down'}] core_api_mock      - http://127.0.0.1:8000")
    print(f"  [{'up  ' if mcp_server_up else 'down'}] mcp_server (HTTP)  - {MCP_SERVER_URL}")

    if not (core_api_up and mcp_server_up):
        print()
        print("This launcher won't start these for you: they're long-running processes that")
        print("need their own terminal. Start whichever is down, then re-run this:")
        if not core_api_up:
            print()
            print("  Terminal - mock backend:")
            print(f'    "{VENV_PYTHON}" -m uvicorn src.core_api_mock.main:app --reload --app-dir "{PROJECT_ROOT}"')
        if not mcp_server_up:
            print()
            print("  Terminal - MCP server, HTTP mode (PowerShell):")
            print('    $env:MCP_TRANSPORT = "streamable-http"')
            print(f'    "{VENV_PYTHON}" "{PROJECT_ROOT / "src" / "mcp_server" / "main.py"}"')
        print()
        print("Not starting the chat script until both are up.")
        return

    print()
    if api_key:
        print("Will forward the chosen gated-access demo key to the agent's tool calls.")
    else:
        print("No demo key chosen - the agent will see free-tier articles only.")

    if dry_run:
        print(f"\n[dry-run] Would run: \"{VENV_PYTHON}\" \"{SETUP_SCRIPT}\" (MCP_DEMO_API_KEY {'set' if api_key else 'unset'})")
        return

    print(f"\nStarting {SETUP_SCRIPT.name} - it will ask for your Gemini API key, then drop into a chat loop.")
    env = dict(os.environ)
    if api_key:
        env["MCP_DEMO_API_KEY"] = api_key
    else:
        env.pop("MCP_DEMO_API_KEY", None)
    subprocess.run([str(VENV_PYTHON), str(SETUP_SCRIPT)], cwd=PROJECT_ROOT, env=env)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
