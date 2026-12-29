"""
n8n connection to this project's MCP server, over streamable-http.

Different shape from every other client here: n8n is wired up entirely by
hand inside its own UI (add an MCP Client node, point it at the server) -
there's no config file or deeplink to automate, so this module's job is
detection and clear guidance, not writing anything.

It also deliberately does NOT start core_api_mock, mcp_server, or n8n
itself. All three are long-running services that need to run concurrently
in their own terminals (see docs/setup_n8n.md) - backgrounding two or three
of them from a single script invocation risks leaving orphaned processes
behind once this script exits, with no handle left to stop them. Instead,
this checks which of the three are already listening on their expected
ports and prints the exact command for whichever isn't, so starting them
stays a visible, user-controlled action in the user's own terminal.

Always offered (see detect.ALWAYS_OFFERED) - like Gemini CLI, n8n has no
persistent "installed" state; detect_n8n() just confirms `npx` is
available, checked here too for a clear failure instead of a raw
subprocess error.

No credential handling: n8n's MCP Client node talks to the server with no
auth configured (see docs/setup_n8n.md), so there's nothing for
mcp_sdk.auth to resolve here.
"""

from __future__ import annotations

import socket
import sys
import webbrowser
from pathlib import Path

from mcp_sdk.launcher.detect import detect_n8n

PROJECT_ROOT = Path(__file__).resolve().parents[3]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
MCP_SERVER_PATH = PROJECT_ROOT / "src" / "mcp_server" / "main.py"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
CORE_API_MOCK_HOST_PORT = ("127.0.0.1", 8000)
MCP_SERVER_HOST_PORT = ("127.0.0.1", 9000)
N8N_HOST_PORT = ("127.0.0.1", 5678)
N8N_URL = "http://localhost:5678"


def _port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("n8n + internal-system-bridge setup")
    print("-------------------------------------")

    detection = detect_n8n()
    if not detection.installed:
        print(f"Can't set up n8n: {detection.detail}")
        print("Install Node.js (which provides npx), then try again.")
        sys.exit(1)

    if not VENV_PYTHON.exists():
        print(f"Expected a venv at {VENV_PYTHON}, but it doesn't exist.")
        print("Create it first, e.g.: python -m venv venv ; venv\\Scripts\\python.exe -m pip install -e .")
        sys.exit(1)

    core_api_up = _port_open(*CORE_API_MOCK_HOST_PORT)
    mcp_server_up = _port_open(*MCP_SERVER_HOST_PORT)
    n8n_up = _port_open(*N8N_HOST_PORT)

    print()
    print("Status of the three processes this needs (each stays in its own terminal):")
    print(f"  [{'up  ' if core_api_up else 'down'}] core_api_mock      - http://127.0.0.1:8000")
    print(f"  [{'up  ' if mcp_server_up else 'down'}] mcp_server (HTTP)  - {MCP_SERVER_URL}")
    print(f"  [{'up  ' if n8n_up else 'down'}] n8n                - {N8N_URL}")

    if not (core_api_up and mcp_server_up and n8n_up):
        print()
        print("This launcher won't start these for you: three concurrent long-running")
        print("processes can't be safely backgrounded from one script call without risking")
        print("orphaned processes once this script exits. Start whichever is down, each in")
        print("its own terminal:")
        if not core_api_up:
            print()
            print("  Terminal - mock backend:")
            print(f'    "{VENV_PYTHON}" -m uvicorn src.core_api_mock.main:app --reload --app-dir "{PROJECT_ROOT}"')
        if not mcp_server_up:
            print()
            print("  Terminal - MCP server, HTTP mode (PowerShell):")
            print('    $env:MCP_TRANSPORT = "streamable-http"')
            print(f'    "{VENV_PYTHON}" "{MCP_SERVER_PATH}"')
        if not n8n_up:
            print()
            print("  Terminal - n8n:")
            print("    npx n8n")
            print("    (first run downloads n8n - a minute or two; wait for the http://localhost:5678 message)")

    print()
    print(f"Once all three are up, inside n8n ({N8N_URL}):")
    print("  1. Click 'Add workflow' to start a new, blank workflow.")
    print("  2. Click + to add a node, search 'MCP', add the 'MCP Client' node (not 'MCP Server Trigger').")
    print("  3. In its settings:")
    print(f"       Server URL / Endpoint: {MCP_SERVER_URL}")
    print("       Transport / Connection type: HTTP Streamable (not SSE)")
    print("       Authentication: None")
    print("       Operation: Execute Tool")
    print("       Tool: 'From list' -> Choose... (fetches the live tool list over the connection)")
    print("  4. Select a tool (e.g. check_core_api_health) and run just that node.")
    print("  5. Check its output panel for a successful result.")

    if dry_run:
        if n8n_up:
            print(f"\n[dry-run] n8n looks up - would open {N8N_URL} in a browser.")
        return

    if n8n_up:
        print(f"\nOpening {N8N_URL} in a browser...")
        webbrowser.open(N8N_URL)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
