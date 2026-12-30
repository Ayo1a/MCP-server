"""
Cursor connection to this project's MCP server, over streamable-http.

Different shape from the other wire_<client>.py modules: Cursor needs no API
key of its own (it has its own built-in AI/account) - the only credential
involved here is this project's gated-access demo key, which Cursor forwards
as an HTTP header on every MCP request. The whole flow is: ensure
.cursor/mcp.json declares that header (with a placeholder, never the literal
value - see ensure_mcp_json), then trigger Cursor's own one-time "install
this MCP server" deeplink, same mechanism docs/setup_cursor.md documents
manually.

Header + env-var substitution confirmed against Cursor's own documented
mcp.json schema: a server entry's "headers" values support "${env:VAR}"
substitution, resolved from the OS environment - so the literal demo key
never has to be written into this file at all (which, since it now lives
in WORKSPACE_DIR rather than this project, also isn't git-tracked). The
deeplink carries the identical "headers" entry in its base64 config blob,
so a fresh one-click install also gets it, not just a pre-existing
mcp.json.

What this deliberately does NOT do: click the approval prompt Cursor shows
for the deeplink, or close/restart Cursor itself if it's already open -
both require the user.

Opens WORKSPACE_DIR (an empty folder outside this project), not this
project's own folder - Cursor is a general-purpose coding agent with its
own shell/file tools, and a real run found Goose using exactly that kind
of tool to read gated data straight off disk when opened inside this
project (see docs/research/findings.md #8). This is a mitigation, not a
security boundary - see workspace.py's docstring for what it doesn't cover.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import webbrowser

from mcp_sdk.launcher.detect import detect_cursor
from mcp_sdk.launcher.workspace import WORKSPACE_DIR

SERVER_NAME = "internal-system-bridge"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
API_KEY_ENV_VAR = "MCP_API_KEY"
MCP_JSON_PATH = WORKSPACE_DIR / ".cursor" / "mcp.json"


def _server_entry() -> dict:
    return {"url": MCP_SERVER_URL, "headers": {"X-API-Key": f"${{env:{API_KEY_ENV_VAR}}}"}}


def _build_deeplink() -> str:
    config_b64 = base64.b64encode(json.dumps(_server_entry()).encode("utf-8")).decode("ascii")
    return f"cursor://anysphere.cursor-deeplink/mcp/install?name={SERVER_NAME}&config={config_b64}"


def _build_mcp_json(existing: dict) -> dict:
    """Preserves any other servers already configured in this workspace
    file; only our own entry is ever (re)written. The header value is
    always the same "${env:MCP_API_KEY}" placeholder regardless of which
    demo key (if any) this particular run uses - only the env var's actual
    value changes between runs, never this file."""
    config = dict(existing)
    servers = dict(config.get("mcpServers", {}))
    servers[SERVER_NAME] = _server_entry()
    config["mcpServers"] = servers
    return config


def ensure_mcp_json(*, dry_run: bool) -> bool:
    """Returns True if .cursor/mcp.json was (or, in dry-run, would be) changed."""
    existing = {}
    if MCP_JSON_PATH.exists():
        existing = json.loads(MCP_JSON_PATH.read_text(encoding="utf-8")) or {}

    desired = _build_mcp_json(existing)
    if desired == existing:
        print(f"{MCP_JSON_PATH} already up to date.")
        return False

    if dry_run:
        print(f"[dry-run] would update {MCP_JSON_PATH} (mcpServers.{SERVER_NAME}.headers)")
        return True

    MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    MCP_JSON_PATH.write_text(json.dumps(desired, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {MCP_JSON_PATH}")
    return True


def _is_process_running(image_name: str) -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return image_name.lower() in result.stdout.lower()


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("Cursor + internal-system-bridge setup")
    print("-----------------------------------------")

    detection = detect_cursor()
    if not detection.installed:
        print(f"Cursor not detected: {detection.detail}")
        print("Install Cursor from cursor.com/download (make sure its CLI, 'cursor', ends up on PATH),")
        print("then try again.")
        sys.exit(1)
    print(f"Cursor detected at: {detection.detail}")

    ensure_mcp_json(dry_run=dry_run)

    deeplink = _build_deeplink()

    if dry_run:
        print("\n[dry-run] would open an isolated workspace in Cursor (not this project's folder):")
        print(f"  cursor {WORKSPACE_DIR}")
        print("[dry-run] would open the MCP install deeplink:")
        print(f"  {deeplink}")
        if api_key:
            print(f"[dry-run] would set {API_KEY_ENV_VAR} for that Cursor process only")
        return

    if _is_process_running("Cursor.exe"):
        print()
        print("Cursor already appears to be running. A newly-set environment variable")
        print(f"({API_KEY_ENV_VAR}) will likely NOT reach an already-open Cursor process -")
        print("close Cursor completely (not just the window) and re-run this launcher")
        print("for the key to actually take effect, if you need a specific tier.")

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\nOpening an isolated workspace in Cursor ({WORKSPACE_DIR}) - not this project's folder,")
    print("so Cursor's own shell/file tools can't read this project's mock data off disk.")
    env = {**os.environ, API_KEY_ENV_VAR: api_key} if api_key else None
    subprocess.run(["cursor", str(WORKSPACE_DIR)], shell=True, env=env)

    print("Triggering the MCP server install deeplink...")
    webbrowser.open(deeplink)

    print()
    print(f"Cursor should now show a one-time approval prompt for '{SERVER_NAME}' - approve it.")
    print("Make sure core_api_mock and mcp_server (HTTP mode) are running before testing a tool call.")


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
