"""
Interactive entry point behind `python -m mcp_sdk.launcher`.

Shows what's detected on this machine (see detect.py), lets the user pick
one of the 9 supported clients/integrations, and dispatches to that client's
wire_<client>.py module. Each wire_<client>.py is expected to expose
`run(*, dry_run: bool = False, api_key: str | None = None) -> None` - this
file only needs to find and call it, so adding a new client never requires
touching cli.py itself. A client whose wire_<client>.py doesn't exist yet
(most of them, for now) just gets a "not built yet" message pointing at its
docs/setup_<client>.md.

`--dry-run` on the launcher's own command line (`python -m mcp_sdk.launcher
--dry-run`) is forwarded to whichever wire_<client>.py gets picked, so every
client gets the same "show the plan, touch nothing" option for free.

After picking a client, the user is asked once which gated-access demo key
to use (free/subscriber/none) - see config/demo_keys.json. These are
intentionally fake, public demo keys (not secrets), so this is a plain menu
pick, not a credential prompt; no keychain involved. This applies to all 9
clients, including n8n - n8n has no git-tracked config file to inject a key
into (see docs/research/gated_access_design.md), but it still needs the
chosen key passed through to wire_n8n.run(), which sets it only in its own
n8n subprocess's environment (see wire_n8n.py). A previous version of this
file special-cased n8n to always pass api_key=None here, silently dropping
whichever key the user picked - see docs/research/findings.md for that bug.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Callable

from mcp_sdk.launcher.detect import ALWAYS_OFFERED, CLIENTS, ClientName, Detection, detect_all

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEMO_KEYS_PATH = PROJECT_ROOT / "config" / "demo_keys.json"

LABELS: dict[ClientName, str] = {
    "cursor": "Cursor",
    "vscode": "VS Code (Copilot, Agent Mode)",
    "goose": "Goose",
    "claude_desktop": "Claude Desktop (MCPB extension, stdio)",
    "librechat": "LibreChat (Docker)",
    "gemini_cli": "Gemini CLI",
    "n8n": "n8n",
    "langchain": "LangChain (library, runs scripts/setup_langchain.py)",
    "llamaindex": "LlamaIndex (library, runs scripts/setup_llamaindex.py)",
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


def _choose_demo_key() -> str | None:
    """Which gated-access demo key (see config/demo_keys.json) to use for
    this connection. Returns None for "no key" - which mcp_server already
    treats the same as the "free" tier, so skipping is a valid choice, not
    an error."""
    keys = json.loads(DEMO_KEYS_PATH.read_text(encoding="utf-8"))
    print("\nUse the free or subscriber demo key for this connection?")
    print(f"  f. free       ({keys['free']})")
    print(f"  s. subscriber ({keys['subscriber']})")
    print("  n. none (same as free - no key sent)")
    choice = input("> ").strip().lower()
    if choice == "s":
        return keys["subscriber"]
    if choice == "f":
        return keys["free"]
    return None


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

    api_key = _choose_demo_key()
    run(dry_run=dry_run, api_key=api_key)


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    detections = detect_all()
    client = _choose(detections)
    if client is None:
        return
    _dispatch(client, dry_run=dry_run)


if __name__ == "__main__":
    main()
