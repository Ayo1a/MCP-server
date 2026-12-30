"""
n8n connection to this project's MCP server, over streamable-http.

Goal: one launcher command, with as few manual steps as possible. After
it, the only manual steps left are the one-time n8n owner-account
signup in the browser, and clicking Execute.

Everything below was verified against a real, pinned, locally installed
n8n 2.49.9 - not guessed. In particular: the exact node type string, its
field names, and the resourceLocator/credential JSON shapes were
confirmed by actually running `n8n import:workflow` /
`n8n export:workflow --all` against that real install and reading back
what it stored; the key-delivery mechanism below was confirmed by
actually executing the imported workflow (`n8n execute --id=...`) with
both demo keys and checking the real `caller_tier`/`key_status`/
`LEAK-MARKER` fields in its output - not just that the import succeeded.

## Why this is not a straight port of the other wire_<client>.py modules

Every other networked client (Cursor, Gemini CLI, Goose, VS Code,
LibreChat) has its own first-class way to template a config file with a
header + an env-var placeholder, so this project only ever needed to
write that one file. n8n has no such file - workflows and credentials
live in its own SQLite database, reachable only through its CLI's
import/export commands or its UI. So the "config file" this module
writes is a *workflow JSON* (standard n8n export format) plus a
*credential JSON*, both imported into that database via the n8n CLI
instead of read directly by n8n at connect time.

## Node used: "MCP Client", not "MCP Client Tool"

n8n's @n8n/n8n-nodes-langchain package ships TWO related nodes:
- "MCP Client Tool" (`mcpClientTool`) - a sub-node meant to be wired into
  an AI Agent node, which decides which tool to call and with what
  arguments. Not used here - no AI Agent, no model, no LLM key, per
  instruction.
- "MCP Client" (`mcpClient`) - described by its own source as a
  "Standalone MCP Client". It runs like any ordinary n8n node: wired
  directly after a Manual Trigger, with a fixed tool name and fixed
  input, no agent involved. This is the one this module generates.
  Confirmed via `node_modules/@n8n/n8n-nodes-langchain/dist/nodes/mcp/
  McpClient/McpClient.node.js` in a real install: internal name
  `mcpClient`, `typeVersion` `[1, 1.1]` (default `1.1`), workflow JSON
  type string `@n8n/n8n-nodes-langchain.mcpClient`.

As of 2.49.9, this node has no separate "Operation" field (older n8n
versions, and this project's own docs/setup_n8n.md before this change,
described one) - selecting a tool and running the node IS the
operation; there's nothing else to choose.

## The API key: an $env expression, not a literal value, in a Header Auth credential

The generated credential's `value` field is the literal string
`={{$env.MCP_API_KEY}}` - an n8n expression, never the real key. This
project's own `config/demo_keys.json` key is only ever placed into this
n8n *process's own environment* (`MCP_API_KEY`) right before starting it
- exactly like Goose's `GOOGLE_API_KEY` in `wire_goose.py`. No file this
module writes ever contains the literal key.

This required one additional setting, confirmed necessary and
sufficient by hand: n8n blocks `$env` access in expressions by default
(`N8N_BLOCK_ENV_ACCESS_IN_NODE` defaults to unset, which n8n treats as
blocking). With it unset, a real end-to-end run resolved the credential
to an empty header - `get_article` came back as `caller_tier: free,
key_status: none` even with `MCP_API_KEY` set in the environment and a
real subscriber key. Setting `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (only
in this one n8n process's own environment - see run() below) made the
exact same workflow resolve the expression correctly: a real run with
the subscriber key returned `caller_tier: subscriber, key_status: valid`
and the article's `LEAK-MARKER`; a real run with the free key returned
`caller_tier: free` and no marker. Both were executed for real against
real core_api_mock/mcp_server processes - not assumed from the setting's
name.

**What `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` actually means, stated
plainly**: for as long as *this* n8n process runs, any expression or
Code node in *any* workflow in *this* instance can read any environment
variable this process can see - not just MCP_API_KEY, and not scoped to
this one credential. This is the real, disclosed trade-off for the
"as few manual steps as possible" goal. It is set only in this one
subprocess's own environment (never system-wide, never written to a
file), and this instance has its own isolated data folder with no other
real workflows or secrets in it. No literal key is ever written to any
file by this module, dry-run or not - `_build_credential()`'s only
secret-shaped value is the four-character env var name.

If a future n8n version removes this escape hatch (or it stops working
for some other reason), the fallback is one manual step: leave
`authentication` as `none` in the generated workflow, start n8n, and add
a Header Auth credential by hand in the UI with the real key pasted in -
exactly as the project's `client_connection_matrix.md` already states
for the "no launcher-side mechanism" case. This module does not fall
back automatically, since the $env approach is confirmed working on the
pinned version it targets; it is documented here in case that changes.

## Idempotency: fixed IDs, not a "does it exist" check

The workflow and credential below always import with the same fixed ID
(WORKFLOW_ID / CREDENTIAL_ID). n8n's own `import:workflow`/
`import:credentials` overwrite an existing row with the same ID rather
than creating a second one - confirmed by hand: importing the same
workflow JSON twice, and separately re-importing after adding a
credential reference, left exactly one workflow in
`export:workflow --all` both times (same for the credential). So running
this launcher again - including with a different demo key - simply
re-imports the same two rows; nothing to detect or branch on for that.

## n8n itself: a pinned, persistent install - not `npx n8n` on every run

`npx n8n` downloads and discards a huge dependency tree (confirmed by
hand: ~2 GB unpacked) on every invocation that isn't already warm in
npx's own cache, and that cache can itself fail to clean up on Windows
(file-lock EPERM noise observed first-hand). This module instead expects
a one-time `npm install n8n@2.49.9 --prefix <dir>` into a dedicated,
persistent folder outside this repository, and always invokes that
exact binary afterward - fast and reproducible on every subsequent run.
This module never runs that install itself; it only prints the exact
command (and the confirmed ~2 GB size) and stops, so a multi-gigabyte
download is always the user's own explicit action.

## Binding, data isolation, telemetry

`N8N_LISTEN_ADDRESS=127.0.0.1` and `N8N_HOST=127.0.0.1` are both set -
confirmed by hand that n8n's own default listen address is `::` (all
interfaces); starting it with only `N8N_HOST` set still bound to `::`
in an earlier check, `N8N_LISTEN_ADDRESS` is the one that actually
controls the real listening socket (verified via a real TCP connection
check against the started process, not just the startup banner text,
which also claims 127.0.0.1 even when it isn't the only thing bound).
`N8N_USER_FOLDER` points at a dedicated data folder under the same
install directory - never this project's own folder, never any other
n8n data folder on this machine. `N8N_DIAGNOSTICS_ENABLED=false` and
`N8N_VERSION_NOTIFICATIONS_ENABLED=false` turn off telemetry and the
update-check network call.

## A real manual run found a bug here: the chosen key never arrived

cli.py used to special-case n8n, always calling this module's run() with
api_key=None regardless of what the user picked at the launcher's own
demo-key menu - so a subscriber run silently behaved like free. Fixed in
cli.py (n8n now goes through the same `_choose_demo_key()` path as every
other client); see `docs/research/findings.md` and `tests/test_cli.py`
for the regression test, which goes through `_dispatch()` for all 9
clients rather than calling `run()` directly, since calling run()
directly is exactly what missed this bug the first time.

While fixing that, a second, related gap was closed: this process
inherits the whole shell environment (`{**os.environ}`), and
`N8N_BLOCK_ENV_ACCESS_IN_NODE=false` above means any workflow in this
instance can read any of it via `$env`. Any `MCP_API_KEY` already set in
the inherited environment, or model keys such as `GEMINI_API_KEY`/
`GOOGLE_API_KEY` (not relevant to this client at all - no model is in
scope here), are explicitly removed before the chosen key (if any) is
set - see run() below.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

from mcp_sdk.launcher.detect import detect_n8n
from mcp_sdk.launcher.workspace import WORKSPACE_DIR

PROJECT_ROOT = Path(__file__).resolve().parents[3]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
MCP_SERVER_PATH = PROJECT_ROOT / "src" / "mcp_server" / "main.py"
MCP_SERVER_URL = "http://127.0.0.1:9000/mcp"
CORE_API_MOCK_HOST_PORT = ("127.0.0.1", 8000)
MCP_SERVER_HOST_PORT = ("127.0.0.1", 9000)

# A pinned, persistent npm install - never this repository, never a
# shared/default n8n data location. See module docstring.
N8N_PINNED_VERSION = "2.49.9"
N8N_INSTALL_DIR = Path.home() / "Documents" / "ai_demo_n8n"
N8N_DATA_DIR = N8N_INSTALL_DIR / "data"  # N8N_USER_FOLDER
N8N_BIN = N8N_INSTALL_DIR / "node_modules" / ".bin" / ("n8n.cmd" if os.name == "nt" else "n8n")
N8N_HOST_PORT = ("127.0.0.1", 5678)
N8N_URL = "http://127.0.0.1:5678"

DEMO_API_KEY_ENV_VAR = "MCP_API_KEY"  # gated-access demo key, forwarded as a header to mcp_server

# Fixed on purpose - see module docstring's "Idempotency" section.
WORKFLOW_ID = "c0ffee00-0000-4000-8000-000000000001"
WORKFLOW_NAME = "internal-system-bridge demo"
CREDENTIAL_ID = "c0ffee00-0000-4000-8000-000000000002"
CREDENTIAL_NAME = "internal-system-bridge demo key"
MANUAL_TRIGGER_NODE_ID = "c0ffee00-0000-4000-8000-000000000003"
MCP_CLIENT_NODE_ID = "c0ffee00-0000-4000-8000-000000000004"

# The closed (subscriber-only) article used throughout this project's
# manual client runs (docs/research/manual_runs/) - kept as the default
# here too, for consistency with those evidence files.
DEFAULT_ARTICLE_ID = "art-004"

# Generated into the SAME isolated workspace the general-purpose-agent
# clients use (see workspace.py) - never this repository.
WORKFLOW_JSON_PATH = WORKSPACE_DIR / "n8n_workflow.json"
CREDENTIAL_JSON_PATH = WORKSPACE_DIR / "n8n_credential.json"


def _port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _n8n_installed() -> bool:
    return N8N_BIN.exists()


def build_workflow() -> dict:
    """Confirmed against a real install (see module docstring): this
    exact shape imports cleanly and, once a credential is linked, really
    calls get_article over streamable-http with the resolved key."""
    return {
        "name": WORKFLOW_NAME,
        "id": WORKFLOW_ID,
        "nodes": [
            {
                "parameters": {},
                "id": MANUAL_TRIGGER_NODE_ID,
                "name": "Manual Trigger",
                "type": "n8n-nodes-base.manualTrigger",
                "typeVersion": 1,
                "position": [240, 300],
            },
            {
                "parameters": {
                    "serverTransport": "httpStreamable",
                    "endpointUrl": MCP_SERVER_URL,
                    "authentication": "headerAuth",
                    "tool": {"__rl": True, "mode": "id", "value": "get_article"},
                    "inputMode": "json",
                    "jsonInput": json.dumps({"id": DEFAULT_ARTICLE_ID}, indent=2) + "\n",
                },
                "credentials": {
                    "httpHeaderAuth": {"id": CREDENTIAL_ID, "name": CREDENTIAL_NAME},
                },
                "id": MCP_CLIENT_NODE_ID,
                "name": "MCP Client",
                "type": "@n8n/n8n-nodes-langchain.mcpClient",
                "typeVersion": 1.1,
                "position": [460, 300],
            },
        ],
        "connections": {
            "Manual Trigger": {"main": [[{"node": "MCP Client", "type": "main", "index": 0}]]},
        },
        "active": False,
        "settings": {},
    }


def build_credential() -> list[dict]:
    """The "value" field is an n8n expression (the leading "=" is n8n's
    own expression marker), never the literal key - see module
    docstring's "The API key" section for what was actually confirmed
    about this, including the one setting it depends on."""
    return [
        {
            "id": CREDENTIAL_ID,
            "name": CREDENTIAL_NAME,
            "type": "httpHeaderAuth",
            "data": {
                "name": "X-API-Key",
                "value": f"={{{{$env.{DEMO_API_KEY_ENV_VAR}}}}}",
            },
        }
    ]


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("n8n + internal-system-bridge setup")
    print("-------------------------------------")

    detection = detect_n8n()
    if not detection.installed:
        print(f"Can't set up n8n: {detection.detail}")
        print("Install Node.js (which provides npm/npx), then try again.")
        sys.exit(1)

    if not VENV_PYTHON.exists():
        print(f"Expected a venv at {VENV_PYTHON}, but it doesn't exist.")
        print("Create it first, e.g.: python -m venv venv ; venv\\Scripts\\python.exe -m pip install -e .")
        sys.exit(1)

    core_api_up = _port_open(*CORE_API_MOCK_HOST_PORT)
    mcp_server_up = _port_open(*MCP_SERVER_HOST_PORT)

    print()
    print("Status of the two servers this needs (each in its own terminal):")
    print(f"  [{'up  ' if core_api_up else 'down'}] core_api_mock      - http://127.0.0.1:8000")
    print(f"  [{'up  ' if mcp_server_up else 'down'}] mcp_server (HTTP)  - {MCP_SERVER_URL}")

    if not (core_api_up and mcp_server_up):
        print()
        print("Both must be running first - start whichever is down, each in its own")
        print("terminal, then run this again:")
        if not core_api_up:
            print()
            print("  Terminal - mock backend:")
            print(f'    "{VENV_PYTHON}" -m uvicorn src.core_api_mock.main:app --reload --app-dir "{PROJECT_ROOT}"')
        if not mcp_server_up:
            print()
            print("  Terminal - MCP server, HTTP mode (PowerShell):")
            print('    $env:MCP_TRANSPORT = "streamable-http"')
            print(f'    "{VENV_PYTHON}" "{MCP_SERVER_PATH}"')
        sys.exit(1)

    if not _n8n_installed():
        print()
        print(f"n8n {N8N_PINNED_VERSION} is not installed yet at {N8N_INSTALL_DIR}.")
        print(f"This is a one-time, ~2 GB download (confirmed by hand - 2,034 MB on disk once installed).")
        print("Install it yourself first, then run this again:")
        print()
        print(f'    npm install n8n@{N8N_PINNED_VERSION} --prefix "{N8N_INSTALL_DIR}"')
        sys.exit(1)

    if _port_open(*N8N_HOST_PORT):
        print()
        print(f"Port {N8N_HOST_PORT[1]} is already in use - is n8n (or something else) already running?")
        print("This launcher never reuses or interferes with an already-running server.")
        print("Free that port first, then run this again.")
        sys.exit(1)

    workflow = build_workflow()
    credential = build_credential()

    if dry_run:
        print()
        print(f"[dry-run] would write {WORKFLOW_JSON_PATH}")
        print(f"[dry-run] would write {CREDENTIAL_JSON_PATH} (an $env expression only - never the literal key)")
        print(f"[dry-run] would run: n8n import:credentials --input={CREDENTIAL_JSON_PATH}")
        print(f"[dry-run] would run: n8n import:workflow --input={WORKFLOW_JSON_PATH}")
        print(f"[dry-run] would then start n8n in the foreground on 127.0.0.1:{N8N_HOST_PORT[1]}")
        if api_key:
            print(f"[dry-run] would set {DEMO_API_KEY_ENV_VAR} for that one n8n subprocess only")
        return

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    WORKFLOW_JSON_PATH.write_text(json.dumps(workflow, indent=2), encoding="utf-8")
    CREDENTIAL_JSON_PATH.write_text(json.dumps(credential, indent=2), encoding="utf-8")
    print(f"Wrote {WORKFLOW_JSON_PATH}")
    print(f"Wrote {CREDENTIAL_JSON_PATH} (expression only, no literal key)")

    n8n_env = {**os.environ}
    # n8n inherits this whole environment, and N8N_BLOCK_ENV_ACCESS_IN_NODE
    # below makes any workflow able to read any of it via $env - so any
    # leftover key from this shell (e.g. a previous client's run, or this
    # project's own dev environment) must be scrubbed first. Without this,
    # "none" chosen at the launcher menu would not actually mean none if
    # MCP_API_KEY happened to already be set outside this process, and an
    # inherited GEMINI_API_KEY/GOOGLE_API_KEY would be newly readable by
    # any workflow in this instance even though no model/LLM is in scope
    # here at all.
    for leftover_var in (DEMO_API_KEY_ENV_VAR, "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        n8n_env.pop(leftover_var, None)
    n8n_env.update({
        "N8N_USER_FOLDER": str(N8N_DATA_DIR),
        "N8N_DIAGNOSTICS_ENABLED": "false",
        "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
        # Required for the Header Auth credential's $env expression to
        # resolve at all - see module docstring's "The API key" section
        # for what this does and does not scope to.
        "N8N_BLOCK_ENV_ACCESS_IN_NODE": "false",
        "N8N_LISTEN_ADDRESS": N8N_HOST_PORT[0],
        "N8N_HOST": N8N_HOST_PORT[0],
        "N8N_PORT": str(N8N_HOST_PORT[1]),
    })

    print("Importing credential ...")
    subprocess.run(
        [str(N8N_BIN), "import:credentials", f"--input={CREDENTIAL_JSON_PATH}"],
        env=n8n_env, cwd=N8N_INSTALL_DIR, check=True,
    )
    print("Importing workflow ...")
    subprocess.run(
        [str(N8N_BIN), "import:workflow", f"--input={WORKFLOW_JSON_PATH}"],
        env=n8n_env, cwd=N8N_INSTALL_DIR, check=True,
    )

    if api_key:
        n8n_env[DEMO_API_KEY_ENV_VAR] = api_key

    print()
    print(f"Starting n8n now, on 127.0.0.1:{N8N_HOST_PORT[1]} ...")
    print("First run: open that URL and create the local owner account once (n8n's own one-time setup -")
    print("this launcher never does this for you). Then open the")
    print(f'"{WORKFLOW_NAME}" workflow and click Execute on the "MCP Client" node.')
    print("Ctrl+C here stops n8n.")
    print()
    subprocess.run([str(N8N_BIN), "start"], env=n8n_env, cwd=N8N_INSTALL_DIR)


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
