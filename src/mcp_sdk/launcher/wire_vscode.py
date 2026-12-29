"""
VS Code (GitHub Copilot, Agent Mode) connection to this project's MCP
server, over streamable-http.

Different shape from Cursor's wire_cursor.py: VS Code has no CLI deeplink to
trigger an install, so this project's own .vscode/mcp.json is the actual
connection mechanism, not a one-time action VS Code performs on launch.
This module's job is keeping that file correct and idempotent, then opening
the project in VS Code so Copilot Chat picks it up - there's no "approve a
deeplink" step the way Cursor has.

VS Code's config shape is a known trap, called out in docs/setup_vscode.md:
the top-level key is `servers`, not `mcpServers` like every other client
here, and each entry needs an explicit `"type": "http"` - getting either
wrong tends to fail silently rather than show a clear error.

No credential handling: the server has no auth configured (see
docs/setup_vscode.md), so there's nothing for mcp_sdk.auth to resolve here.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from mcp_sdk.launcher.detect import detect_vscode

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MCP_JSON_PATH = PROJECT_ROOT / ".vscode" / "mcp.json"
SERVER_NAME = "internal-system-bridge"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"


def _build_mcp_json(existing: dict) -> dict:
    """Preserves any other servers already configured in this workspace
    file; only our own entry is ever (re)written."""
    config = dict(existing)
    servers = dict(config.get("servers", {}))
    servers[SERVER_NAME] = {
        "type": "http",
        "url": MCP_SERVER_URL,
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
        print(f"[dry-run] would update {MCP_JSON_PATH} (servers.{SERVER_NAME})")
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
        print("[dry-run] would open this project in VS Code:")
        print(f"  code {PROJECT_ROOT}")
        return

    print(f"\nOpening this project in VS Code ({PROJECT_ROOT})...")
    subprocess.run(["code", str(PROJECT_ROOT)], shell=True)

    print()
    print("In VS Code:")
    print("  1. Open Copilot Chat (chat icon in the sidebar, or Ctrl+Alt+I).")
    print("  2. Switch its mode dropdown from Ask/Edit to Agent - MCP tools only show up there.")
    print(f"  3. Click the tools icon near the chat input and confirm '{SERVER_NAME}' is listed.")
    print("Make sure core_api_mock and mcp_server (HTTP mode) are running, then ask e.g.")
    print("'Check if the core API is healthy.'")


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
