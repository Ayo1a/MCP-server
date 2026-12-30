"""
Goose setup for this project's MCP server, over streamable-http.

Ported from the old scripts/setup_goose.py, with two changes from that
version:

1. Executable discovery (PATH, then the known ~/.local/bin/goose.exe
   fallback) now lives once in detect.py's detect_goose() instead of being
   duplicated here.
2. The Gemini key is resolved through mcp_sdk.auth (env var -> OS keychain
   -> hidden prompt, saved to the keychain) instead of the old `setx
   GOOGLE_API_KEY ...`. `setx` wrote the secret permanently into the
   Windows registry for every future process on the machine - the keychain
   is the narrower, more intentional place for it to live. The key is only
   ever placed into this one `goose session` subprocess's environment
   below (Goose's documented override for reading a provider key without
   touching its own credential store).

One consequence of dropping `setx`: running `goose session` directly in a
new terminal, outside this launcher, won't have GOOGLE_API_KEY set unless
you provide it yourself, e.g.:
    PowerShell:  $env:GOOGLE_API_KEY = "<your key>"; goose session
    bash:        GOOGLE_API_KEY="<your key>" goose session

config.yaml updates are idempotent: only our own `providers.google` and
`extensions.<name>` entries are ever (re)written to their canonical value;
everything else already in the file is preserved as-is.

Gated-access demo key: the extension's `headers` declares X-API-Key as
"${MCP_API_KEY}", with that variable name listed under `env_keys` - both
are required together for Goose to actually expand the placeholder from
its environment. Like the Gemini key above, the chosen demo key is only
ever placed into the one `goose session` subprocess's environment, never
written into config.yaml itself.

`goose session` is started with its working directory set to WORKSPACE_DIR
(an empty folder outside this project), not this project's own folder -
Goose is a general-purpose agent with its own shell/file tools, and a real
run on 2026-12-30 found it using exactly that kind of tool to read gated
data straight off disk (`type src\\core_api_mock\\articles.json`) when
started inside this project with the free key (see
docs/research/findings.md #8). This is a mitigation, not a security
boundary - see workspace.py's docstring for what it doesn't cover.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

from mcp_sdk.auth import resolve_api_key
from mcp_sdk.launcher.detect import detect_goose
from mcp_sdk.launcher.workspace import WORKSPACE_DIR

MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
EXTENSION_NAME = "internal-system-bridge"
MODEL = "gemini-3.5-flash"
GOOGLE_API_KEY_ENV_VAR = "GOOGLE_API_KEY"  # Goose's own override var - distinct from GEMINI_API_KEY (Gemini CLI) / GOOGLE_KEY (LibreChat)
DEMO_API_KEY_ENV_VAR = "MCP_API_KEY"  # gated-access demo key, forwarded as a header to mcp_server
CONFIG_PATH = Path(os.environ["APPDATA"]) / "Block" / "goose" / "config" / "config.yaml"


def _build_config(existing: dict) -> dict:
    """Returns a new dict - never mutates `existing`, so callers can diff
    the two to decide whether a write is actually needed."""
    config = dict(existing)
    config["active_provider"] = "google"

    providers = dict(config.get("providers", {}))
    providers["google"] = {
        "enabled": True,
        "model": MODEL,
        "configured": True,
    }
    config["providers"] = providers

    extensions = dict(config.get("extensions", {}))
    extensions[EXTENSION_NAME] = {
        "enabled": True,
        "type": "streamable_http",
        "name": EXTENSION_NAME,
        "description": "Internal Core API tools (system reports, health check, image metadata) - local dev MCP server",
        "uri": MCP_SERVER_URL,
        "envs": {},
        # Goose only expands a header's ${VAR} placeholder for variables
        # listed here - the literal demo key is never written into this file.
        "env_keys": [DEMO_API_KEY_ENV_VAR],
        "headers": {"X-API-Key": f"${{{DEMO_API_KEY_ENV_VAR}}}"},
        "timeout": 300,
        "socket": None,
        "bundled": None,
    }
    config["extensions"] = extensions
    return config


def ensure_config(*, dry_run: bool) -> bool:
    """Returns True if config.yaml was (or, in dry-run, would be) changed."""
    existing = {}
    if CONFIG_PATH.exists():
        existing = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}

    desired = _build_config(existing)
    if desired == existing:
        print(f"{CONFIG_PATH} already up to date.")
        return False

    if dry_run:
        print(f"[dry-run] would update {CONFIG_PATH} (active_provider, providers.google, extensions.{EXTENSION_NAME})")
        return True

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(yaml.safe_dump(desired, sort_keys=False), encoding="utf-8")
    print(f"Updated {CONFIG_PATH}")
    return True


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("Goose + internal-system-bridge setup")
    print("-------------------------------------")

    detection = detect_goose()
    if not detection.installed:
        print(f"Goose not detected: {detection.detail}")
        print("Install it first - see docs/setup_goose.md.")
        sys.exit(1)
    print(f"Goose detected at: {detection.detail}")

    ensure_config(dry_run=dry_run)

    if dry_run:
        print(f"[dry-run] would resolve {GOOGLE_API_KEY_ENV_VAR} via env var -> OS keychain -> hidden prompt")
        print("(mcp_sdk.auth); never written to a file")
        if api_key:
            print(f"[dry-run] would also set {DEMO_API_KEY_ENV_VAR} (gated-access demo key) for that subprocess")
        print(f"[dry-run] would run: {detection.detail} session   (cwd={WORKSPACE_DIR}, with these env vars set")
        print("only for that subprocess's environment)")
        return

    google_api_key = resolve_api_key(
        GOOGLE_API_KEY_ENV_VAR,
        prompt="Paste your Gemini API key (hidden, from Google AI Studio): ",
    )

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    print()
    print(f"Starting goose session now, in an isolated workspace ({WORKSPACE_DIR}) -")
    print("not this project's folder, so Goose's own shell/file tools can't read this")
    print("project's mock data off disk.")
    print()
    env = {**os.environ, GOOGLE_API_KEY_ENV_VAR: google_api_key}
    if api_key:
        env[DEMO_API_KEY_ENV_VAR] = api_key
    subprocess.run([detection.detail, "session"], env=env, cwd=WORKSPACE_DIR)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
