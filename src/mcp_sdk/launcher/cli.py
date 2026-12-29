"""
Interactive entry point behind `python -m mcp_sdk.launcher`.

Shows what's detected on this machine (see detect.py), lets the user pick
one of the 7 supported clients, and dispatches to that client's
wire_<client>.py module. Each wire_<client>.py is expected to expose
`run(*, dry_run: bool = False) -> None` - this file only needs to find and
call it, so adding a new client never requires touching cli.py itself. A
client whose wire_<client>.py doesn't exist yet (most of them, for now) just
gets a "not built yet" message pointing at its docs/setup_<client>.md.

`--dry-run` on the launcher's own command line (`python -m mcp_sdk.launcher
--dry-run`) is forwarded to whichever wire_<client>.py gets picked, so every
client gets the same "show the plan, touch nothing" option for free.
"""

from __future__ import annotations

import importlib
import sys
from typing import Callable

from mcp_sdk.launcher.detect import ALWAYS_OFFERED, CLIENTS, ClientName, Detection, detect_all

LABELS: dict[ClientName, str] = {
    "cursor": "Cursor",
    "vscode": "VS Code (Copilot, Agent Mode)",
    "goose": "Goose",
    "claude_desktop": "Claude Desktop (MCPB extension, stdio)",
    "librechat": "LibreChat (Docker)",
    "gemini_cli": "Gemini CLI",
    "n8n": "n8n",
}


def _status_mark(client: ClientName, detection: Detection) -> str:
    if detection.installed:
        return "[found]"
    if client in ALWAYS_OFFERED:
        return "[offered]"
    return "[not found]"


def _print_menu(detections: dict[ClientName, Detection]) -> None:
    print("Which client do you want to connect?\n")
    for i, client in enumerate(CLIENTS, start=1):
        detection = detections[client]
        mark = _status_mark(client, detection)
        print(f"  {i}. {LABELS[client]:<32} {mark}  ({detection.detail})")
    print("  0. Quit")


def _choose(detections: dict[ClientName, Detection]) -> ClientName | None:
    _print_menu(detections)
    choice = input("\n> ").strip().lower()
    if choice in ("0", "", "q", "quit"):
        return None
    if not choice.isdigit() or not (1 <= int(choice) <= len(CLIENTS)):
        print(f"Not a valid choice: {choice!r}")
        return None
    return CLIENTS[int(choice) - 1]


def _dispatch(client: ClientName, *, dry_run: bool = False) -> None:
    module_name = f"mcp_sdk.launcher.wire_{client}"
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        print(f"\n{LABELS[client]} setup isn't built into the launcher yet.")
        print(f"For now, see docs/setup_{client}.md.")
        return

    run: Callable[..., None] | None = getattr(module, "run", None)
    if run is None:
        raise AttributeError(f"{module_name} must define a run() function")
    run(dry_run=dry_run)


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    detections = detect_all()
    client = _choose(detections)
    if client is None:
        return
    _dispatch(client, dry_run=dry_run)


if __name__ == "__main__":
    main()
