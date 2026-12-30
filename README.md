# 🛠️ MCP Server — Gated-Access Demo, Project Architecture & Context

This document is the single source of truth for the project's architecture, directory structure, and current state. It is designed to quickly bring a reader (human or AI assistant) up to speed.

**What this project demonstrates:** a config-driven MCP ("Model Context Protocol") layer that lets several different AI tools (Cursor, VS Code, Goose, Claude Desktop, Gemini CLI, n8n, LibreChat, plus the LangChain/LlamaIndex libraries) connect to the same backend data, including data that is *gated* — some of it requires a subscriber-tier key, the rest is free. Adding a new tool is a one-line JSON edit, never a code change.

---

## ⚠️ This is a demo, not a security system

The "gated content" is 30 invented newspaper articles (`src/core_api_mock/articles.json`), half free and half subscriber-only. The two "subscriber"/"free" keys in `config/demo_keys.json` are **intentionally fake, public, committed-to-git demo keys** — that file says so explicitly. Access is enforced entirely inside `core_api_mock` (`src/core_api_mock/main.py`'s `_resolve_tier()`), a mock standing in for a real paid-content provider's backend — **not** by the MCP layer itself, which only forwards whichever key a caller gives it (see `experiments/RESULTS.md`'s E5 analysis for exactly what a real backend swap would require). There is no registration, no password, no OAuth, no session, and no user database. A real deployment would never put a provider's real keys in a client-facing repository like this one — they would stay only on the provider's own server. Do not use this pattern, these keys, or this data as a template for anything handling real credentials or real paid content.

---

## 📁 Project Directory Structure

```text
MCP-SERVER/
│
├── .gitignore               # Ignores venv/, .venv/, __pycache__/, *.pyc, .env
├── README.md                # This document
├── requirements.txt         # Python dependencies (fastapi, uvicorn, mcp, httpx, pyyaml, llama-index-*, langchain-*)
├── pyproject.toml           # Packaging manifest for src/mcp_sdk + optional extras (dev, langchain, llamaindex)
├── manifest.json            # Claude Desktop MCPB extension manifest ("internal-system-bridge")
├── test_mcp.py              # Standalone programmatic test script for the MCP server
│
├── .cursor/mcp.json          # Cursor's own manual-use MCP registration (the launcher uses an isolated workspace instead - see below)
├── .vscode/mcp.json          # VS Code / Copilot Agent Mode's own manual-use registration (same note)
├── .gemini/settings.json     # Gemini CLI's own manual-use registration (same note)
│
├── config/
│   ├── settings.json        # Single source of truth: every tool's name, description, endpoint_url, parameters
│   └── demo_keys.json       # Two fake, public demo keys (free/subscriber) - see the warning above
│
├── docs/                     # One setup guide per client, plus status docs
│   ├── setup_claude_desktop.md
│   ├── setup_cursor.md
│   ├── setup_n8n.md
│   ├── setup_gemini_cli.md
│   ├── setup_goose.md
│   ├── setup_vscode.md
│   ├── setup_llamaindex.md
│   ├── setup_langchain.md
│   ├── setup_librechat.md
│   ├── project_status_summary.md     # Structured status report
│   └── research/                     # Design docs, findings, and real test/verification evidence
│       ├── gated_access_design.md    # The approved design for the gating demo, verbatim
│       ├── findings.md               # One dated entry per problem found, proven vs. likely-cause-only
│       ├── client_connection_matrix.md  # Current, authoritative per-client status (supersedes client_verification.md below)
│       ├── client_verification.md    # An earlier snapshot - see the note at its top
│       ├── manual_runs/              # Real manual client-run transcripts
│       ├── screenshots/              # Real screenshots backing the manual runs
│       └── test_results/             # Dated, hashed pytest + JUnit evidence for every test run
│
├── experiments/               # M.Sc. results-chapter experiments (separate from the gated-access demo itself)
│   ├── RESULTS.md             # Full write-up: setup, results, charts, interpretation, limitations per experiment
│   ├── e1_*.py … e6_*.py      # One script per experiment (E1 integration effort … E6 ablation)
│   ├── results/                # Raw CSV output per experiment
│   └── figures/                 # PNG charts per experiment
│
├── scripts/                  # Thin deprecation wrappers - each just calls its mcp_sdk.launcher.wire_<client>.run()
│   ├── setup_cursor.py
│   ├── setup_gemini_cli.py
│   ├── setup_goose.py
│   ├── setup_llamaindex.py
│   ├── setup_langchain.py
│   └── setup_librechat.py
│
├── tests/                     # pytest suite - 184 tests across 16 files (see "Tests" below)
│   ├── test_detect.py
│   ├── test_thin_wrappers.py
│   ├── test_core_api_gating.py          # Real HTTP tests against core_api_mock's gating
│   ├── test_mcp_server_tools.py         # build_url(), key resolution, unit-level
│   ├── test_mcp_client_gating_e2e.py    # Real end-to-end gating tests, both transports
│   ├── test_integrations_e2e.py         # LangChain/LlamaIndex adapters against a real running server
│   ├── test_setup_scripts.py
│   ├── test_wire_claude_desktop.py
│   ├── test_wire_cursor.py
│   ├── test_wire_gemini_cli.py
│   ├── test_wire_goose.py
│   ├── test_wire_langchain.py
│   ├── test_wire_librechat.py
│   ├── test_wire_llamaindex.py
│   ├── test_wire_n8n.py
│   └── test_wire_vscode.py
│
└── src/
    │
    ├── core_api_mock/        # Mock internal Core API (FastAPI) — port 8000. Where gating is actually enforced.
    │   ├── main.py            # 5 real endpoints + the one gating check (_resolve_tier) and key_status classification
    │   └── articles.json      # 30 invented articles, half free / half subscriber-only
    │
    ├── mcp_server/            # Outer wrapper MCP server (FastMCP) — port 9000 / stdio
    │   └── main.py            # Loads config/settings.json, registers one tool per entry — no hardcoded tool functions
    │
    └── mcp_sdk/               # Shared client + credential helper + universal launcher + library integrations
        ├── __init__.py
        ├── client.py          # McpClient: one typed async client wrapping both stdio and streamable-http, with api_key support
        ├── auth.py            # resolve_api_key(): env var -> OS keychain (keyring) -> hidden prompt, never a file
        ├── errors.py
        ├── integrations/      # Adapters for library-based clients (not launched apps)
        │   ├── langchain.py   # get_langchain_tools(url, api_key) -> list[BaseTool]
        │   └── llamaindex.py  # get_llamaindex_tools(url, api_key) -> list[FunctionTool]
        └── launcher/          # python -m mcp_sdk.launcher — interactive setup for all 9 clients/integrations
            ├── __init__.py
            ├── __main__.py     # entry point for `python -m mcp_sdk.launcher`
            ├── cli.py          # menu + demo-key prompt + dispatch to wire_<client>.run(dry_run=..., api_key=...)
            ├── detect.py       # detect_<client>() for all 9 clients/integrations + detect_all()
            ├── workspace.py    # Isolated workspace folder (outside this project) for the 4 general-purpose-agent clients
            ├── wire_claude_desktop.py
            ├── wire_cursor.py
            ├── wire_gemini_cli.py
            ├── wire_goose.py
            ├── wire_langchain.py
            ├── wire_librechat.py
            ├── wire_llamaindex.py
            ├── wire_n8n.py
            └── wire_vscode.py
```

---

## ⚙️ How It Works

**Two processes, one config file:**

- `core_api_mock` (`:8000`) — a FastAPI backend simulating a real data provider. Serves 3 system-data endpoints (text report, image metadata, health check) plus 2 gated article endpoints (`search_articles`, `get_article`). **This is where access control actually lives** — `_resolve_tier()` is the one and only gating check in the whole demo, and `_resolve_key_status()` separately reports whether a key was recognized (`none`/`unknown`/`valid`) without affecting what's returned. It is never called directly by any external client, only via `mcp_server`.
- `mcp_server` (`:9000` or stdio) — a FastMCP wrapper (`mcp.server.fastmcp`, bundled in the official `mcp` package — **not** a separate `fastmcp` dependency). At import time it loads `config/settings.json` once and registers one MCP tool per entry via a generic `make_tool(endpoint_url, parameters)` factory. **Adding a tool is a one-line JSON edit — never a code change** (measured directly in `experiments/RESULTS.md`'s E1: 5 lines of JSON, 0 Python files touched, vs. 12 lines/1 file for a hand-written equivalent). `mcp_server` forwards whichever `X-API-Key` a caller gives it (header over HTTP, `MCP_API_KEY` env var over stdio) straight through to `core_api_mock` — it enforces no gating logic of its own.

**The server currently exposes 5 tools:** `fetch_system_text_report`, `fetch_system_image_metadata`, `check_core_api_health`, `search_articles` (parameter: `q`, optional), `get_article` (parameter: `id`, required).

**Transport is an environment variable, not a rewrite.** `MCP_TRANSPORT` selects:
- `stdio` (default) — the server is spawned as a subprocess by the client (Claude Desktop, MCP Inspector).
- `streamable-http` — the server listens on `MCP_HOST`:`MCP_PORT` (default `127.0.0.1:9000`) and serves the real MCP protocol at `/mcp`, for any client that connects over the network instead of spawning the process itself.

Both transports expose the exact same tools and the same backend, and both support the same gated-access key — only *how* a client reaches the server, and *how* the key gets there, changes.

`TransportSecuritySettings` explicitly allow-lists `127.0.0.1`, `localhost`, and `host.docker.internal` (all on `MCP_PORT`), so Dockerized clients such as LibreChat aren't rejected by the SDK's default DNS-rebinding protection.

---

## 🔒 Dependency Pins

- **`mcp==1.30.0`** (v1 API, pinned). `mcp` 2.x is a breaking rewrite: `FastMCP` was renamed to `MCPServer`, `streamablehttp_client` was renamed to `streamable_http_client`, and `MCPServer`'s constructor dropped the `host`/`port`/`transport_security` kwargs that `mcp_server/main.py` relies on for the LibreChat `host.docker.internal` fix described above. **Live-verified**: `experiments/e6_ablation.py`'s 5th ablation installs `mcp` with no version pin in a separate temporary venv and reproduces this exact break (`ModuleNotFoundError`/`ImportError`, down to the library's own suggested-fix text).
- **`llama-index-tools-mcp==0.4.8`** (pinned down from its latest release) to satisfy `mcp<2` — newer releases require `mcp<3,>=2.0.0`.

`pip check` reports no broken requirements with both pins in place.

---

## 🚀 Installation

```powershell
# From the project root. Use a real Windows Python (not an MSYS2/UCRT64 one -
# on some machines a bare "python" resolves to one of those first, which
# creates a venv\bin\ layout instead of venv\Scripts\; if venv\Scripts\python.exe
# doesn't exist after this step, try "py -3.12 -m venv venv" instead).
python -m venv venv
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -e ".[dev]"
```

This installs `mcp_sdk` plus its core dependencies (`mcp==1.30.0`, `httpx`, `keyring`, `pyyaml`) and `pytest` - enough for the launcher, the test suite, and `mcp_server` itself. **It does not include `fastapi`/`uvicorn`**, which `core_api_mock` needs to run (they're not declared in `pyproject.toml` at all, only in `requirements.txt` below) - install one more thing before trying to start it:

```powershell
venv\Scripts\python.exe -m pip install -r requirements.txt
```

This single file installs everything: `fastapi`, `uvicorn`, the same core dependencies as above, and the full LangChain/LlamaIndex stack together (unlike `pyproject.toml`'s two separate, smaller optional extras below) - the simplest path if you just want everything working. If you'd rather install only what you need, `pyproject.toml` also defines two granular extras for the two library integrations:

```powershell
venv\Scripts\python.exe -m pip install -e ".[langchain]"    # langchain-mcp-adapters, langgraph, langchain-google-genai
venv\Scripts\python.exe -m pip install -e ".[llamaindex]"   # llama-index-core, llama-index-tools-mcp==0.4.8, llama-index-llms-google-genai
```

Both can be combined with `dev`: `pip install -e ".[dev,langchain,llamaindex]"` - this still won't include `fastapi`/`uvicorn` either; use `requirements.txt` for those regardless of which extras you pick.

---

## 🔌 Connected Clients

**The launcher (`python -m mcp_sdk.launcher`) is the recommended way to connect any client** — it detects what's installed, prompts once for which demo key (free/subscriber/none) to use, and wires that client's own config mechanism for you. See `docs/research/client_connection_matrix.md` for the current, authoritative per-client table (launcher command, manual steps remaining, how the key is sent, where it's stored, and a verification status for each of the 9 entries) — that file supersedes the per-client status table that used to live here. `docs/research/client_verification.md` is an earlier snapshot, kept for history; its header links to the current table.

The launcher offers 9 entries: **Cursor, VS Code, Goose, Claude Desktop, Gemini CLI, n8n, LibreChat** (installed applications), plus **LangChain** and **LlamaIndex** (library integrations — the launcher runs a small chat script built on `src/mcp_sdk/integrations/`). Goose, Gemini CLI, Cursor, and VS Code are opened in an isolated workspace folder outside this project (see `src/mcp_sdk/launcher/workspace.py`) rather than this project's own folder — a mitigation for a real finding (`docs/research/findings.md` #8/#9a) that a general-purpose coding agent's own shell/file tools can otherwise read gated mock data directly off disk, bypassing the MCP layer entirely. This is **explicitly not a security boundary** — see that file's own docstring for what it doesn't cover.

For Claude Desktop specifically: manual edits to `claude_desktop_config.json` **do not work** on the Microsoft Store build — it overwrites the file on launch. Use **Settings → Extensions → Install Unpackaged Extension**, pointed at this repo's `manifest.json`, instead (the launcher still handles the demo-key side of this for you).

---

## 🏃 Running Locally

**Easiest: just the launcher**, once a venv is set up (see Installation above):
```powershell
venv\Scripts\python.exe -m mcp_sdk.launcher
```
It starts nothing by itself for most clients (it checks `core_api_mock`/`mcp_server` are already running and tells you the exact command if not) — see below for starting those two directly.

**Terminal 1 — mock backend (always required):**
```powershell
venv\Scripts\python.exe -m uvicorn src.core_api_mock.main:app --reload
```

**Terminal 2 — MCP server:**
```powershell
# stdio, via the MCP Inspector - needs one more install first (not in pyproject.toml
# or requirements.txt): venv\Scripts\python.exe -m pip install "mcp[cli]"
venv\Scripts\mcp.exe dev src/mcp_server/main.py

# or, for any HTTP-based client (n8n, Cursor, Gemini CLI, Goose, VS Code, LibreChat...):
$env:MCP_TRANSPORT = "streamable-http"
venv\Scripts\python.exe src\mcp_server\main.py
```

Then either run the launcher, or follow the relevant `docs/setup_<client>.md` guide for manual setup.

---

## ✅ Tests

A `pytest` suite under `tests/` covers `src/mcp_sdk`, `src/mcp_server`, and `src/core_api_mock`: **184 tests across 16 files** (dated, hashed evidence for every full run is saved in `docs/research/test_results/`).

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest
```

Some tests (`test_mcp_client_gating_e2e.py`, `test_integrations_e2e.py`, `test_core_api_gating.py`) start real `core_api_mock`/`mcp_server` subprocesses and are **skipped, not failed**, if ports 8000/9000 are already in use by something else — a complete run (0 skipped) needs those ports free first.

Coverage includes:
- `detect.py` contracts, idempotency/`--dry-run`/fail-fast behavior for every `wire_<client>.py`, and runtime-only secret injection (credentials land only in a subprocess's `env`, never written to disk or left in `os.environ` afterward) — all isolated via `tmp_path`/`monkeypatch`, never touching a real system file or launching a real interactive session.
- Real, end-to-end gated-access tests over both transports: free/subscriber/no-key/unknown-key, path-traversal and malformed-id rejection, an undeclared extra tool argument never changing the resolved tier, `key_status` correctness, and concurrent different-key connections never crossing over.
- The two library integration adapters (`get_langchain_tools`/`get_llamaindex_tools`) against a real running server.

---

## 🧪 Experiments (M.Sc. results chapter)

`experiments/` holds a separate set of measured experiments answering the thesis's research questions (integration effort, access-control coverage, performance cost, scaling, a theoretical backend-replacement analysis, and a component ablation) — see `experiments/RESULTS.md` for the full write-up, including which numbers are measured vs. calculated, charts, and stated limitations. These experiments that needed to modify code ran in separate copies of this project outside it, never in this repository's own `src/`/`config/`/`scripts/`/`tests/`.

---

## 📌 Open Items

- No native-MCP bridge yet for Slack / Teams / Make (same shape n8n used before it got native `streamable-http` support).
- Cline, Windsurf, Zed, Genspark, Amazon Bedrock, Microsoft Copilot Studio, and ChatGPT are not yet connected — Copilot Studio and ChatGPT additionally require a public HTTPS tunnel, which doesn't exist yet.
- See `docs/research/client_connection_matrix.md` for which of the 9 connected clients/integrations are "documented, not verified" vs. verified with a real manual run.
