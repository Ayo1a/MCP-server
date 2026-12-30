"""
Gemini CLI setup for this project's MCP server (streamable-http, via a
settings.json this module writes into an isolated workspace folder - see
below).

Always offered (see detect.ALWAYS_OFFERED) - Gemini CLI has no persistent
"installed" state of its own to detect; it runs via `npx @google/gemini-cli`
each time, so the only real pre-flight is "is npx available"
(detect_gemini_cli()), checked here too so a user who picks it from the menu
gets a clear reason instead of a raw subprocess failure.

Two things a fresh clone needs:
1. A Gemini API key.
2. The folder Gemini CLI is opened in marked as trusted - Gemini CLI
   disables all MCP servers in a folder it hasn't seen before.

Ported from the old scripts/setup_gemini_cli.py, with the same change
already made for Goose: the key is resolved through mcp_sdk.auth (env var ->
OS keychain -> hidden prompt) instead of `setx GEMINI_API_KEY ...`, which
wrote it permanently into the Windows registry. It's now only ever placed
into the one `npx @google/gemini-cli` subprocess's environment below.

Consequence: running `npx @google/gemini-cli` directly, outside this
launcher, won't have GEMINI_API_KEY set unless you provide it yourself:
    PowerShell:  $env:GEMINI_API_KEY = "<your key>"; npx @google/gemini-cli
    bash:        GEMINI_API_KEY="<your key>" npx @google/gemini-cli

trustedFolders.json updates are idempotent: only WORKSPACE_DIR's own entry
is ever (re)written; every other trusted folder already in the file
(including this project's own folder, trusted from before this workspace
change) is left untouched.

Gated-access demo key: settings.json's mcpServers.generic-system.headers
declares X-API-Key as "${MCP_API_KEY}" - Gemini CLI's own documented
${VAR_NAME} substitution, resolved from the environment at startup. Like
the Gemini key above, the chosen demo key is only ever placed into this
one subprocess's environment, never written into settings.json itself.

This module writes settings.json into WORKSPACE_DIR (an empty folder
outside this project) and opens Gemini CLI there, not in this project's
own folder - Gemini CLI is a general-purpose agent with its own shell/file
tools, and a real run found Goose using exactly that kind of tool to read
gated data straight off disk when opened inside this project (see
docs/research/findings.md #8). This project's own committed
`.gemini/settings.json` (in this project's folder) still exists for manual,
non-launcher use documented in docs/setup_gemini_cli.md - it's simply not
what this launcher path uses or writes to any more. This is a mitigation,
not a security boundary - see workspace.py's docstring for what it doesn't
cover.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from mcp_sdk.auth import resolve_api_key
from mcp_sdk.launcher.detect import detect_gemini_cli
from mcp_sdk.launcher.workspace import WORKSPACE_DIR

TRUSTED_FOLDERS_PATH = Path.home() / ".gemini" / "trustedFolders.json"
SETTINGS_PATH = WORKSPACE_DIR / ".gemini" / "settings.json"
GEMINI_API_KEY_ENV_VAR = "GEMINI_API_KEY"  # Gemini CLI's own var - distinct from GOOGLE_API_KEY (Goose) / GOOGLE_KEY (LibreChat)
DEMO_API_KEY_ENV_VAR = "MCP_API_KEY"  # gated-access demo key, forwarded as a header to mcp_server
SERVER_NAME = "generic-system"  # the name already committed in .gemini/settings.json - not renamed here
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"


def _normalized_workspace_path() -> str:
    # Gemini CLI stores trust keys as lowercase, forward-slash paths
    # (verified against a real entry in trustedFolders.json).
    return str(WORKSPACE_DIR).replace("\\", "/").lower()


def _build_trusted_folders(existing: dict) -> dict:
    trusted = dict(existing)
    trusted[_normalized_workspace_path()] = "TRUST_FOLDER"
    return trusted


def ensure_trusted(*, dry_run: bool) -> bool:
    """Returns True if trustedFolders.json was (or, in dry-run, would be) changed."""
    existing = {}
    if TRUSTED_FOLDERS_PATH.exists():
        existing = json.loads(TRUSTED_FOLDERS_PATH.read_text(encoding="utf-8")) or {}

    desired = _build_trusted_folders(existing)
    if desired == existing:
        print(f"{WORKSPACE_DIR} is already trusted ({TRUSTED_FOLDERS_PATH}).")
        return False

    if dry_run:
        print(f"[dry-run] would trust {WORKSPACE_DIR} in {TRUSTED_FOLDERS_PATH}")
        return True

    TRUSTED_FOLDERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRUSTED_FOLDERS_PATH.write_text(json.dumps(desired, indent=2), encoding="utf-8")
    print(f"Trusted {WORKSPACE_DIR} -> {TRUSTED_FOLDERS_PATH}")
    return True


def _build_settings(existing: dict) -> dict:
    """Preserves any other servers already configured in this committed
    file; only our own entry is ever (re)written. Gemini CLI's own
    documented ${VAR_NAME} substitution resolves the header value from
    the environment at CLI startup - the literal demo key is never
    written here."""
    config = dict(existing)
    servers = dict(config.get("mcpServers", {}))
    servers[SERVER_NAME] = {
        "url": MCP_SERVER_URL,
        "type": "http",
        "description": "Generic System MCP Server (local)",
        "headers": {"X-API-Key": f"${{{DEMO_API_KEY_ENV_VAR}}}"},
    }
    config["mcpServers"] = servers
    return config


def ensure_settings_json(*, dry_run: bool) -> bool:
    """Returns True if .gemini/settings.json was (or, in dry-run, would be) changed."""
    existing = {}
    if SETTINGS_PATH.exists():
        existing = json.loads(SETTINGS_PATH.read_text(encoding="utf-8")) or {}

    desired = _build_settings(existing)
    if desired == existing:
        print(f"{SETTINGS_PATH} already up to date.")
        return False

    if dry_run:
        print(f"[dry-run] would update {SETTINGS_PATH} (mcpServers.{SERVER_NAME}.headers)")
        return True

    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(desired, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {SETTINGS_PATH}")
    return True


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("Gemini CLI + internal-system-bridge setup")
    print("-------------------------------------------")

    detection = detect_gemini_cli()
    if not detection.installed:
        print(f"Can't set up Gemini CLI: {detection.detail}")
        print("Install Node.js (which provides npx), then try again.")
        sys.exit(1)

    ensure_trusted(dry_run=dry_run)
    ensure_settings_json(dry_run=dry_run)

    if dry_run:
        print(f"[dry-run] would resolve {GEMINI_API_KEY_ENV_VAR} via env var -> OS keychain -> hidden prompt")
        print("(mcp_sdk.auth); never written to a file or the registry")
        if api_key:
            print(f"[dry-run] would also set {DEMO_API_KEY_ENV_VAR} (gated-access demo key) for that subprocess")
        print(f"[dry-run] would run: npx @google/gemini-cli   (cwd={WORKSPACE_DIR}, not this project's")
        print("folder, with these env vars set only for that subprocess's environment)")
        return

    gemini_api_key = resolve_api_key(
        GEMINI_API_KEY_ENV_VAR,
        prompt="Paste your Gemini API key (hidden, from Google AI Studio): ",
    )

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    print()
    print(f"Starting Gemini CLI now, in an isolated workspace ({WORKSPACE_DIR}) - not this")
    print("project's folder, so Gemini CLI's own shell/file tools can't read this project's")
    print("mock data off disk.")
    print()
    env = {**os.environ, GEMINI_API_KEY_ENV_VAR: gemini_api_key}
    if api_key:
        env[DEMO_API_KEY_ENV_VAR] = api_key
    subprocess.run(["npx", "@google/gemini-cli"], cwd=WORKSPACE_DIR, env=env, shell=True)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
