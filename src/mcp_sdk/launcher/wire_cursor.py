"""
Cursor connection to this project's MCP server, over streamable-http.

Different shape from the other wire_<client>.py modules: Cursor needs no API
key (it has its own built-in AI/account) and no config file write - the MCP
server registration (.cursor/mcp.json) is already committed in this repo, so
there's nothing to generate or keep idempotent here. The whole job is
triggering Cursor's own one-time "install this MCP server" deeplink, the
same mechanism docs/setup_cursor.md documents manually.

What this deliberately does NOT do: click the approval prompt Cursor shows
for the deeplink. That's Cursor's own one-time trust gate, not something to
script around.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import webbrowser
from pathlib import Path

from mcp_sdk.launcher.detect import detect_cursor

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SERVER_NAME = "internal-system-bridge"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"


def _build_deeplink() -> str:
    config_b64 = base64.b64encode(json.dumps({"url": MCP_SERVER_URL}).encode("utf-8")).decode("ascii")
    return f"cursor://anysphere.cursor-deeplink/mcp/install?name={SERVER_NAME}&config={config_b64}"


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

    mcp_json = PROJECT_ROOT / ".cursor" / "mcp.json"
    if not mcp_json.exists():
        print(f"Note: {mcp_json} not found - the deeplink below is self-contained and still works,")
        print("but this project's committed Cursor config appears to be missing.")

    deeplink = _build_deeplink()

    if dry_run:
        print("\n[dry-run] would open this project in Cursor:")
        print(f"  cursor {PROJECT_ROOT}")
        print("[dry-run] would open the MCP install deeplink:")
        print(f"  {deeplink}")
        return

    print(f"\nOpening this project in Cursor ({PROJECT_ROOT})...")
    subprocess.run(["cursor", str(PROJECT_ROOT)], shell=True)

    print("Triggering the MCP server install deeplink...")
    webbrowser.open(deeplink)

    print()
    print(f"Cursor should now show a one-time approval prompt for '{SERVER_NAME}' - approve it.")
    print("Make sure core_api_mock and mcp_server (HTTP mode) are running before testing a tool call.")


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
