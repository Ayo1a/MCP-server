"""
Claude Desktop connection to this project's MCP server - stdio only.

Claude Desktop (current builds) doesn't support hand-edited
`claude_desktop_config.json` - the app treats that file as its own managed
settings store and strips unrecognized keys on launch (see
docs/setup_claude_desktop.md). The only working path is installing a local
**MCPB extension** via Settings -> Extensions -> Advanced settings ->
Install Unpackaged Extension, pointed at a folder containing a
manifest.json. That click-through has no CLI or deeplink (unlike Cursor),
so it can't be automated - what this module *can* do is keep manifest.json
itself correct and idempotent, and validate it, so the manual step always
has a working file to point at.

Locked as stdio-only: Claude Desktop spawns the server itself as a child
process over stdio (manifest.json's mcp_config), it never connects over
HTTP like Cursor/Goose/n8n/LibreChat do.

No mcp_sdk.auth use here - unlike LibreChat, there's no separate API key to
resolve; tool calls run under the user's own Claude Desktop session.

Gated-access demo key: manifest.json declares a `user_config` field marked
`sensitive: true` - Claude Desktop's own documented mechanism for secrets
in an MCPB manifest, which it stores in the OS keychain itself (Windows
Credential Manager here) rather than plaintext, referenced in
`mcp_config.env` as `${user_config.demo_api_key}`. Like VS Code's `inputs`,
this launcher can't pre-fill it - the user types/pastes it once into Claude
Desktop's own extension settings UI when installing/configuring the
extension; run() prints the chosen value so there's nothing to remember.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from mcp_sdk.launcher.detect import detect_claude_desktop

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MANIFEST_PATH = PROJECT_ROOT / "manifest.json"
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
SERVER_NAME = "internal-system-bridge"
DEMO_API_KEY_ENV_VAR = "MCP_API_KEY"  # gated-access demo key - stdio, so mcp_server reads it directly from its own env
USER_CONFIG_KEY = "demo_api_key"


def _build_manifest(existing: dict) -> dict:
    """Preserves whatever's already in manifest.json (author, description,
    version, ...) and only recomputes the `server` block - the one part
    that's tied to this machine's project path and must stay accurate
    (this is exactly what went stale during the cp1252 path migration)."""
    manifest = dict(existing)
    manifest.setdefault("manifest_version", "0.3")
    manifest.setdefault("name", SERVER_NAME)
    manifest.setdefault("version", "1.0.0")
    manifest.setdefault(
        "description",
        "MCP wrapper exposing internal Core API tools, generated dynamically from config/settings.json",
    )
    manifest.setdefault("author", {"name": "Ayo1a"})
    manifest["user_config"] = {
        USER_CONFIG_KEY: {
            "type": "string",
            "title": "Gated-access demo key",
            "description": "Paste the free or subscriber demo key (see config/demo_keys.json). Leave blank for the free tier.",
            "sensitive": True,
            "required": False,
        }
    }
    manifest["server"] = {
        "type": "python",
        "entry_point": "src/mcp_server/main.py",
        "mcp_config": {
            "command": str(VENV_PYTHON),
            "args": ["${__dirname}/src/mcp_server/main.py"],
            "env": {DEMO_API_KEY_ENV_VAR: f"${{user_config.{USER_CONFIG_KEY}}}"},
        },
    }
    return manifest


def ensure_manifest(*, dry_run: bool) -> bool:
    """Returns True if manifest.json was (or, in dry-run, would be) changed."""
    existing = {}
    if MANIFEST_PATH.exists():
        existing = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    desired = _build_manifest(existing)
    if desired == existing:
        print(f"{MANIFEST_PATH} already up to date.")
        return False

    if dry_run:
        print(f"[dry-run] would update {MANIFEST_PATH} (server.entry_point / mcp_config / user_config.{USER_CONFIG_KEY})")
        return True

    MANIFEST_PATH.write_text(json.dumps(desired, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {MANIFEST_PATH}")
    return True


def _validate_manifest() -> None:
    """Best-effort only - mcpb validate is a sanity check, not a hard
    requirement, so a missing `npx`/network hiccup shouldn't block setup."""
    npx = shutil.which("npx")
    if not npx:
        print("('npx' not found - skipping manifest schema validation; install Node.js to enable it.)")
        return
    try:
        subprocess.run(
            [npx, "@anthropic-ai/mcpb", "validate", str(MANIFEST_PATH)],
            cwd=PROJECT_ROOT,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        print(f"Warning: manifest validation reported an issue (exit {e.returncode}) - review the output above.")


def _print_manual_steps(api_key: str | None) -> None:
    print()
    print("Manual step (Claude Desktop has no CLI/deeplink to automate this):")
    print("  1. In Claude Desktop: Settings -> Extensions -> Advanced settings.")
    print("  2. Click 'Install Unpackaged Extension'.")
    print(f"  3. Select this project's root folder: {PROJECT_ROOT}")
    print(f"  4. It should install as '{SERVER_NAME}' - set its tool permission to Always Allow.")
    print("     It will ask for the 'Gated-access demo key' (a sensitive field, stored by")
    print("     Claude Desktop itself in the OS keychain) - this launcher can't pre-fill it.")
    if api_key:
        print(f"     Paste this value when prompted: {api_key}")
    else:
        print("     Leave it blank if you want the free tier (no key).")
    print("  5. Start a NEW chat (existing chats don't pick up newly installed extensions) and ask e.g.")
    print("     'Check if the core API is healthy.' (core_api_mock must be running first.)")


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("Claude Desktop + internal-system-bridge setup")
    print("-----------------------------------------------")

    detection = detect_claude_desktop()
    if not detection.installed:
        print(f"Claude Desktop not detected: {detection.detail}")
        print("Download it from claude.ai/download and launch it once so it initializes its app data,")
        print("then try again.")
        sys.exit(1)
    print(f"Claude Desktop detected at: {detection.detail}")

    if not VENV_PYTHON.exists():
        print(f"Expected a venv at {VENV_PYTHON}, but it doesn't exist.")
        print("Create it first, e.g.: python -m venv venv ; venv\\Scripts\\python.exe -m pip install -e .")
        sys.exit(1)

    ensure_manifest(dry_run=dry_run)
    if MANIFEST_PATH.exists():
        _validate_manifest()

    if dry_run:
        print("\n[dry-run] stopping here - no files changed, nothing opened.")
        return

    print(f"\nOpening {PROJECT_ROOT} in File Explorer so you can select it in the dialog below...")
    try:
        os.startfile(PROJECT_ROOT)  # noqa: S606 - local folder, user-initiated
    except OSError as e:
        print(f"(couldn't auto-open Explorer: {e} - navigate there manually)")

    _print_manual_steps(api_key)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
