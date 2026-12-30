"""
VS Code (GitHub Copilot, Agent Mode) connection to this project's MCP
server, over streamable-http.

Different shape from Cursor's wire_cursor.py: VS Code has no CLI deeplink to
trigger an install, so a workspace .vscode/mcp.json (see WORKSPACE_DIR
below) is the actual connection mechanism, not a one-time action VS Code
performs on launch. This module's job is keeping that file correct and
idempotent, then opening the workspace in VS Code so Copilot Chat picks it
up - there's no "approve a deeplink" step the way Cursor has.

VS Code's config shape is a known trap, called out in docs/setup_vscode.md:
the top-level key is `servers`, not `mcpServers` like every other client
here, and each entry needs an explicit `"type": "http"` - getting either
wrong tends to fail silently rather than show a clear error.

Gated-access demo key: uses VS Code's own `inputs` + `${input:<id>}`
mechanism (a `password: true` prompt, cached by VS Code itself after first
entry) rather than `${env:VAR}` substitution in headers - confirmed via a
real, currently-open VS Code bug (microsoft/vscode#336232) that
`${env:VAR}` is not reliably substituted in mcp.json server headers. This
means the launcher cannot pre-fill the key the way it does for Cursor/
Gemini CLI/Goose: the user has to type/paste it once into VS Code's own
prompt the first time it connects (the launcher prints the exact value to
use, so there's nothing to remember). Switching keys later requires
clearing VS Code's cached input value for this id - that's a VS Code-side
action with no scriptable file-based override by design.

Opens WORKSPACE_DIR (an empty folder outside this project), not this
project's own folder - VS Code's Copilot Agent Mode is a general-purpose
coding agent with its own shell/file tools, and a real run found Goose
using exactly that kind of tool to read gated data straight off disk when
opened inside this project (see docs/research/findings.md #8). This is a
mitigation, not a security boundary - see workspace.py's docstring for
what it doesn't cover.
"""

from __future__ import annotations

import json
import subprocess
import sys

from mcp_sdk.launcher.detect import detect_vscode
from mcp_sdk.launcher.workspace import WORKSPACE_DIR

MCP_JSON_PATH = WORKSPACE_DIR / ".vscode" / "mcp.json"
SERVER_NAME = "internal-system-bridge"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
INPUT_ID = "mcpApiKey"


def _build_mcp_json(existing: dict) -> dict:
    """Preserves any other servers/inputs already configured in this
    workspace file; only our own entries are ever (re)written."""
    config = dict(existing)

    # Update our own input entry in place if it's already there, so an
    # unrelated pre-existing input's position is never disturbed (replacing
    # a list wholesale, even with identical content, would otherwise look
    # like a change every time just from reordering).
    inputs = list(config.get("inputs", []))
    our_input = {
        "id": INPUT_ID,
        "type": "promptString",
        "description": "internal-system-bridge gated-access demo key (free or subscriber)",
        "password": True,
    }
    existing_index = next((i for i, entry in enumerate(inputs) if entry.get("id") == INPUT_ID), None)
    if existing_index is not None:
        inputs[existing_index] = our_input
    else:
        inputs.append(our_input)
    config["inputs"] = inputs

    servers = dict(config.get("servers", {}))
    servers[SERVER_NAME] = {
        "type": "http",
        "url": MCP_SERVER_URL,
        "headers": {"X-API-Key": f"${{input:{INPUT_ID}}}"},
    }
    config["servers"] = servers
    return config


def ensure_mcp_json(*, dry_run: bool) -> bool:
    """Returns True if .vscode/mcp.json was (or, in dry-run, would be) changed."""
    existing = {}
    if MCP_JSON_PATH.exists():
        existing = json.loads(MCP_JSON_PATH.read_text(encoding="utf-8")) or {}

    desired = _build_mcp_json(existing)
    if desired == existing:
        print(f"{MCP_JSON_PATH} already up to date.")
        return False

    if dry_run:
        print(f"[dry-run] would update {MCP_JSON_PATH} (inputs.{INPUT_ID}, servers.{SERVER_NAME}.headers)")
        return True

    MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    MCP_JSON_PATH.write_text(json.dumps(desired, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {MCP_JSON_PATH}")
    return True


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("VS Code + internal-system-bridge setup")
    print("-----------------------------------------")

    detection = detect_vscode()
    if not detection.installed:
        print(f"VS Code not detected: {detection.detail}")
        print("Install VS Code from code.visualstudio.com (make sure its CLI, 'code', ends up on PATH),")
        print("then try again.")
        sys.exit(1)
    print(f"VS Code detected at: {detection.detail}")

    ensure_mcp_json(dry_run=dry_run)

    if dry_run:
        print("[dry-run] would open an isolated workspace in VS Code (not this project's folder):")
        print(f"  code {WORKSPACE_DIR}")
        return

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\nOpening an isolated workspace in VS Code ({WORKSPACE_DIR}) - not this project's folder,")
    print("so Copilot's own shell/file tools can't read this project's mock data off disk.")
    subprocess.run(["code", str(WORKSPACE_DIR)], shell=True)

    print()
    print("In VS Code:")
    print("  1. Open Copilot Chat (chat icon in the sidebar, or Ctrl+Alt+I).")
    print("  2. Switch its mode dropdown from Ask/Edit to Agent - MCP tools only show up there.")
    print(f"  3. Click the tools icon near the chat input and confirm '{SERVER_NAME}' is listed.")
    print("     The FIRST time it connects, VS Code will prompt for the gated-access demo key")
    print("     (its own secure input - this launcher can't pre-fill it: VS Code's ${env:VAR}")
    print("     substitution in mcp.json headers has a known bug, microsoft/vscode#336232).")
    if api_key:
        print(f"     Paste this value when prompted: {api_key}")
    else:
        print("     Leave it blank / cancel if you want the free tier (no key).")
    print("Make sure core_api_mock and mcp_server (HTTP mode) are running, then ask e.g.")
    print("'Check if the core API is healthy.'")


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
