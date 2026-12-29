"""
Detects which of this project's supported clients are actually present on
this machine - nothing more. cli.py uses this to decide what to show/offer,
and each wire_<client>.py uses its own detect_<client>() for a fail-fast
pre-flight check before it writes any config (e.g. wire_librechat.py calling
detect_librechat() instead of discovering a broken Docker setup mid-deploy).

This module never writes config, launches a client, or resolves credentials
- see mcp_sdk.auth for credentials and wire_<client>.py for everything else.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

ClientName = Literal[
    "cursor",
    "vscode",
    "goose",
    "claude_desktop",
    "librechat",
    "gemini_cli",
    "n8n",
    "langchain",
    "llamaindex",
]

# Fixed presentation order for the 9 launcher-managed clients/integrations.
CLIENTS: tuple[ClientName, ...] = (
    "cursor",
    "vscode",
    "goose",
    "claude_desktop",
    "librechat",
    "gemini_cli",
    "n8n",
    "langchain",
    "llamaindex",
)

# cli.py offers these regardless of what detect() finds: gemini_cli/n8n have
# no persistent "installed" state of their own (both just need `npx`), and
# langchain/llamaindex are library integrations run via `scripts/setup_*.py`
# rather than a separate installed application.
ALWAYS_OFFERED: frozenset[ClientName] = frozenset(
    {"gemini_cli", "n8n", "langchain", "llamaindex"}
)


@dataclass(frozen=True)
class Detection:
    """Result of probing one client. `installed` is what callers should
    branch on; `detail` is the resolved path or failure reason, for display."""

    client: ClientName
    installed: bool
    detail: str


def detect_cursor() -> Detection:
    path = shutil.which("cursor")
    if path:
        return Detection("cursor", True, path)
    return Detection("cursor", False, "'cursor' not found on PATH")


def detect_vscode() -> Detection:
    path = shutil.which("code")
    if path:
        return Detection("vscode", True, path)
    return Detection("vscode", False, "'code' not found on PATH")


_GOOSE_FALLBACK = Path.home() / ".local" / "bin" / "goose.exe"


def detect_goose() -> Detection:
    path = shutil.which("goose")
    if path:
        return Detection("goose", True, path)
    if _GOOSE_FALLBACK.exists():
        return Detection("goose", True, str(_GOOSE_FALLBACK))
    return Detection("goose", False, f"'goose' not on PATH and not found at {_GOOSE_FALLBACK}")


def detect_claude_desktop() -> Detection:
    """stdio-only client. This only checks the app itself is installed - it
    says nothing about whether the MCPB extension is, which is a one-time
    manual step (see docs/setup_claude_desktop.md)."""
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        packages = Path(local_appdata) / "Packages"
        if packages.is_dir():
            for entry in packages.iterdir():
                if entry.name.startswith("Claude_"):
                    return Detection("claude_desktop", True, str(entry))
    appdata = os.environ.get("APPDATA")
    if appdata:
        classic = Path(appdata) / "Claude"
        if classic.is_dir():
            return Detection("claude_desktop", True, str(classic))
    return Detection(
        "claude_desktop", False, "no Claude app data under LOCALAPPDATA\\Packages or APPDATA"
    )


def detect_librechat() -> Detection:
    """The one client wired to Docker. Runs both pre-flight checks the
    locked-in design calls for (docker info, docker compose version) and
    fails fast here rather than letting wire_librechat.py find out mid-deploy."""
    try:
        subprocess.run(["docker", "info"], capture_output=True, check=True)
        subprocess.run(["docker", "compose", "version"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        return Detection("librechat", False, f"Docker not ready: {e}")
    return Detection("librechat", True, "docker info + docker compose version both succeeded")


def detect_gemini_cli() -> Detection:
    """Always offered (see ALWAYS_OFFERED) - this only reports whether `npx`
    is available to actually run it."""
    path = shutil.which("npx")
    if path:
        return Detection("gemini_cli", True, path)
    return Detection("gemini_cli", False, "'npx' not found on PATH")


def detect_n8n() -> Detection:
    """Always offered (see ALWAYS_OFFERED) - same npx check as gemini_cli."""
    path = shutil.which("npx")
    if path:
        return Detection("n8n", True, path)
    return Detection("n8n", False, "'npx' not found on PATH")


def detect_langchain() -> Detection:
    """Always offered (see ALWAYS_OFFERED) - this is a library integration
    run via scripts/setup_langchain.py, not an installed application, so
    this only reports whether the optional dependency group is importable."""
    try:
        import langchain_mcp_adapters  # noqa: F401
    except ImportError:
        return Detection(
            "langchain",
            False,
            'langchain-mcp-adapters not installed - run: pip install -e ".[langchain]"',
        )
    return Detection("langchain", True, "langchain_mcp_adapters is importable")


def detect_llamaindex() -> Detection:
    """Always offered (see ALWAYS_OFFERED) - same reasoning as detect_langchain,
    for the LlamaIndex optional dependency group."""
    try:
        import llama_index.tools.mcp  # noqa: F401
    except ImportError:
        return Detection(
            "llamaindex",
            False,
            'llama-index-tools-mcp not installed - run: pip install -e ".[llamaindex]"',
        )
    return Detection("llamaindex", True, "llama_index.tools.mcp is importable")


_DETECTORS: dict[ClientName, Callable[[], Detection]] = {
    "cursor": detect_cursor,
    "vscode": detect_vscode,
    "goose": detect_goose,
    "claude_desktop": detect_claude_desktop,
    "librechat": detect_librechat,
    "gemini_cli": detect_gemini_cli,
    "n8n": detect_n8n,
    "langchain": detect_langchain,
    "llamaindex": detect_llamaindex,
}


def detect_all() -> dict[ClientName, Detection]:
    """Probe every client, in CLIENTS order."""
    return {client: _DETECTORS[client]() for client in CLIENTS}
