# 🛠️ MCP Server — Gated-Access Demo, Project Architecture & Context

This document is the single source of truth for the project's architecture, directory structure, and current state. It is designed to quickly bring a reader (human or AI assistant) up to speed.

**What this project demonstrates:** a config-driven MCP ("Model Context Protocol") layer that lets several different AI tools (Cursor, VS Code, Goose, Claude Desktop, Gemini CLI, n8n, LibreChat, plus the LangChain/LlamaIndex libraries) connect to the same backend data, including data that is *gated* — some of it requires a subscriber-tier key, the rest is free. Adding a new tool is a one-line JSON edit, never a code change. A second, separate channel — **WebMCP**, a draft browser API behind an experimental Chrome flag — is also implemented and compared against MCP on the same backend; see the "WebMCP channel" section below.

---

## ⚠️ This is a demo, not a security system

The "gated content" is 30 invented newspaper articles (`src/core_api_mock/articles.json`), half free and half subscriber-only. The two "subscriber"/"free" keys in `config/demo_keys.json` are **intentionally fake, public, committed-to-git demo keys** — that file says so explicitly. Access is enforced entirely inside `core_api_mock` (`src/core_api_mock/main.py`'s `_resolve_tier()`), a mock standing in for a real paid-content provider's backend — **not** by the MCP layer itself, which only forwards whichever key a caller gives it (see `experiments/RESULTS.md`'s E5 analysis, and **E8** for that same claim actually tested against a second, genuinely different mock backend — swapped in via a 1-file, 3-line `config/settings.json` edit, 0 leaks/0 mismatches across 176 real checks). There is no registration, no password, no OAuth, no session, and no user database. A real deployment would never put a provider's real keys in a client-facing repository like this one — they would stay only on the provider's own server. Do not use this pattern, these keys, or this data as a template for anything handling real credentials or real paid content.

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
│       ├── webmcp_plan.md            # Approved plan for the WebMCP channel + comparison (steps 1-5)
│       ├── webmcp_knowledge.md       # WebMCP background, design decisions, and the final results (section 9)
│       ├── manual_runs/              # Real manual client-run transcripts
│       ├── screenshots/              # Real screenshots backing the manual runs
│       └── test_results/             # Dated, hashed pytest + JUnit evidence for every test run
│
├── experiments/               # M.Sc. results-chapter experiments (separate from the gated-access demo itself)
│   ├── RESULTS.md             # Full write-up: setup, results, charts, interpretation, limitations per experiment
│   ├── e1_*.py … e6_*.py      # One script per experiment (E1 integration effort … E6 ablation)
│   ├── webmcp/                 # WebMCP vs. MCP channel comparison (E7 in RESULTS.md - supplementary, outside the 5 RQs)
│   │   ├── step4_comparison.py  # One script, one command - identity/leak/isolation/invalid-input/add-tool/timing
│   │   ├── run_live_demo.py     # One command: starts both servers, opens real Chrome at /demo, stops only its own processes
│   │   ├── save_demo_screenshots.py  # Saves free/subscriber screenshots of /demo to docs/research/screenshots/
│   │   ├── chrome_launch.py     # Shared real-Chrome launch config (temp profile only, never the personal one)
│   │   └── results/              # CSV/JSON output, incl. explicitly-named superseded/before-fix runs (kept, not deleted)
│   ├── backend_swap/           # RQ4 tested in practice (E8 in RESULTS.md - E5's analysis, actually built and run)
│   │   ├── DESIGN.md            # Design + expected result per case, written and committed before anything ran
│   │   ├── provider_b_app.py    # A second, deliberately different mock backend - 5 variants, 1 env var
│   │   ├── provider_b_stories.json / provider_b_demo_keys.json  # Provider B's own invented data and fake keys
│   │   ├── e8_backend_swap.py   # One command runs the whole experiment, incl. building the swap copy outside this repo
│   │   └── results/              # CSV output (reference/Provider-B gating, identity check, incompatible variants, swap diff)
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
├── tests/                     # pytest suite - 269 tests across 21 files (see "Tests" below)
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
│   ├── test_wire_vscode.py
│   ├── test_cli.py                      # Launcher menu -> _dispatch() -> each client's run(), all 9 clients
│   ├── test_webmcp_playwright.py        # Real Chrome registers/calls one WebMCP tool (step 1)
│   ├── test_webmcp_site.py              # Real end-to-end tests of webmcp_site itself (step 2)
│   ├── test_webmcp_tools_browser.py     # Real Chrome: tool registration/calling, Origin checks (step 3)
│   ├── test_provider_b_gating.py        # Real HTTP tests against Provider B's own gating (E8), all 5 variants
│   └── webmcp_fixtures/                 # Static HTML fixtures served over real HTTP for the above
│
└── src/
    │
    ├── core_api_mock/        # Mock internal Core API (FastAPI) — port 8000. Where gating is actually enforced.
    │   ├── main.py            # 5 real endpoints + the one gating check (_resolve_tier) and key_status classification
    │   └── articles.json      # 30 invented articles, half free / half subscriber-only
    │
    ├── webmcp_site/           # WebMCP demo site (FastAPI) — port 8080. Free/subscriber login, tool registration.
    │   ├── main.py             # Login/logout, article pages, GET /api/tools, POST /api/tools/call, GET /demo
    │   ├── exposed_tools.json  # Which of config/settings.json's tools this site may publish/call at all
    │   ├── templates/          # Jinja2 templates, auto-escaped (no |safe anywhere) - incl. demo.html (the live demo page)
    │   └── static/webmcp_tools.js  # The one file using document.modelContext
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

For n8n specifically: unlike every other client here, n8n has no config file to template — the launcher generates a workflow (`Manual Trigger` → `MCP Client`) and a Header Auth credential whose value is an `={{$env.MCP_API_KEY}}` expression (never a literal key in any file), imports both via the n8n CLI, and starts n8n itself with the key only in that one process's environment. This needs a one-time, ~2 GB pinned install (`npm install n8n@2.49.9 --prefix <dir>` — the launcher prints the exact command if it's missing) and, once n8n is running, creating the local-only owner account in the browser the first time. See `docs/setup_n8n.md` for the full mechanism and its one disclosed trade-off. **Verified** with both demo keys through the real launcher menu and the real browser UI (2026-12-30) — one fixed tool call via the "MCP Client" node, no AI model or agent involved (`docs/research/manual_runs/2026-12-30_n8n_free_and_subscriber.txt`, `docs/research/screenshots/n8n_free.png`, `n8n_subscriber.png`).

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

## 🌐 WebMCP Channel (experimental)

A second, independent channel to the same gated data, alongside the MCP server above: **WebMCP**, a draft browser API (`document.modelContext`, behind Chrome's `--enable-features=WebMCP` experimental flag) that lets a page register tools directly, instead of going through a separate MCP server process.

- **`src/webmcp_site/`** (port 8080) — a small FastAPI site: free/subscriber login (no password, a demo), article list/detail pages, and the two endpoints that publish/run tools: `GET /api/tools` (name/description/input-schema only — never an internal URL) and `POST /api/tools/call` (one endpoint for every tool call; rejects a tool not in `exposed_tools.json`, a foreign or missing `Origin`, and any input field a tool's own schema doesn't declare). The API key lives only in the server's in-memory session store — the browser gets a random session cookie, never the key.
- **`src/webmcp_site/static/webmcp_tools.js`** — the one file where `document.modelContext` is used; no-ops if the API is absent, so the site works as an ordinary page without it.
- It reuses exactly one function from `mcp_server` (`build_url`, for input validation) and reads the same `config/settings.json` tool definitions — `config/settings.json`, `src/core_api_mock`, `src/mcp_server`, and `src/mcp_sdk` were never modified for this work.
- Compared against the MCP channel in `experiments/webmcp/step4_comparison.py` (identity, leak/key-exposure, isolation, invalid input, response time, and the cost of adding a tool) — see `docs/research/webmcp_knowledge.md` section 9 for the full results, conclusion, and limitations (no AI agent used, only Chrome tested, WebMCP is a draft behind a flag, MCP/WebMCP timed from different runtimes), and `experiments/RESULTS.md`'s **E7** for the same write-up in the M.Sc. results-chapter format.

```powershell
venv\Scripts\python.exe -m pip install -e ".[webmcp]"   # playwright (package only, no browser download) + fastapi/uvicorn/jinja2/python-multipart
venv\Scripts\python.exe src\webmcp_site\main.py           # with core_api_mock also running (see "Running Locally")
```

**Live demo page (`/demo`)**: shows the current login, the tools registered on the page via `document.modelContext`, an article picker (defaults to the closed "City Council Approves Budget for Bike Lane Expansion" article — the same one used throughout this project's manual client runs), and a button that calls `get_article` through `executeTool()` exactly as a browser-based agent would — the page states plainly that no AI agent is involved. The result is always inserted as text, never HTML. If Chrome doesn't have the WebMCP flag enabled, the page explains exactly which one is needed instead of silently failing.

One command starts both servers, opens the real installed Chrome (a temporary profile, never the personal one) at `/demo`, and stops only its own two server processes when you close the window or press Ctrl+C — it fails clearly, rather than silently colliding with something else, if port 8000 or 8080 is already in use:

```powershell
venv\Scripts\python.exe experiments\webmcp\run_live_demo.py
```

To save fresh `docs/research/screenshots/webmcp_demo_free.png` / `webmcp_demo_subscriber.png` (same article, same window size, no editing):

```powershell
venv\Scripts\python.exe experiments\webmcp\save_demo_screenshots.py
```

---

## ✅ Tests

A `pytest` suite under `tests/` covers `src/mcp_sdk`, `src/mcp_server`, `src/core_api_mock`, and `src/webmcp_site`: **269 tests across 21 files** (dated, hashed evidence for every full run is saved in `docs/research/test_results/`).

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest
```

Some tests (`test_mcp_client_gating_e2e.py`, `test_integrations_e2e.py`, `test_core_api_gating.py`, `test_webmcp_site.py`, `test_webmcp_tools_browser.py`) start real `core_api_mock`/`mcp_server`/`webmcp_site` subprocesses and are **skipped, not failed**, if ports 8000/8080/9000 are already in use by something else — a complete run (0 skipped) needs those ports free first. The WebMCP browser tests (`test_webmcp_playwright.py`, `test_webmcp_tools_browser.py`) additionally need the `webmcp` extra installed and a real installed Chrome — unlike the port check, **these FAIL rather than skip** if Chrome or Playwright isn't available.

Coverage includes:
- `detect.py` contracts, idempotency/`--dry-run`/fail-fast behavior for every `wire_<client>.py`, and runtime-only secret injection (credentials land only in a subprocess's `env`, never written to disk or left in `os.environ` afterward) — all isolated via `tmp_path`/`monkeypatch`, never touching a real system file or launching a real interactive session.
- Real, end-to-end gated-access tests over both transports: free/subscriber/no-key/unknown-key, path-traversal and malformed-id rejection, an undeclared extra tool argument never changing the resolved tier, `key_status` correctness, and concurrent different-key connections never crossing over.
- The two library integration adapters (`get_langchain_tools`/`get_llamaindex_tools`) against a real running server.
- WebMCP, through the real installed Chrome (temporary profile only): tool registration from `config/settings.json`, free/subscriber access via `executeTool()`, a real cross-origin and a real missing-`Origin` POST both rejected, and that the key/internal URLs never reach the page, storage, cookies, or traffic.

---

## 🧪 Experiments (M.Sc. results chapter)

`experiments/` holds a separate set of measured experiments answering the thesis's research questions (integration effort, access-control coverage, performance cost, scaling, a backend-replacement analysis read from the code, and a component ablation), plus two supplementary experiments outside the 5 research questions: a WebMCP-vs-MCP comparison (E7), and a second, genuinely different mock backend actually swapped in via `config/settings.json` to test the backend-replacement analysis in practice rather than by reading code alone (E8) — see `experiments/RESULTS.md` for the full write-up, including which numbers are measured vs. calculated, charts, and stated limitations. These experiments that needed to modify code ran in separate copies of this project outside it, never in this repository's own `src/`/`config/`/`scripts/`/`tests/`.

---

## 🔎 How to Review This Project

What's needed depends on how deep the review goes:

| To... | You need | Windows commands |
|---|---|---|
| Read the code, results, and test evidence | A browser only | Open the repository in GitHub (or any file viewer) — nothing to install |
| Run the 269 tests | Windows, Python, and the already-installed Chrome browser | See below |
| Run the experiments | Same as above (Windows, Python, installed Chrome) | See below |
| Run the LangChain / LlamaIndex demos | The above, **plus your own Gemini API key** (free tier works) | `venv\Scripts\python.exe scripts\setup_langchain.py` (or `setup_llamaindex.py`) — prompts for the Gemini key itself |
| Run Goose, Cursor, or Claude Desktop live | The above, **plus that tool itself already installed** on the machine | `venv\Scripts\python.exe -m mcp_sdk.launcher` — pick the matching entry |

**Run the 269 tests** (an earlier, smaller count was verified in a fresh clone on 2026-12-30 - see note below on the venv/autocrlf findings from that check, both still relevant; the count has since grown with `test_cli.py` and `test_provider_b_gating.py`, not independently re-verified in a fresh clone since). This work lives on `feature/backend-swap` (built on top of `feature/n8n`, `feature/webmcp`) - clone it from a local copy, from GitHub if pushed, or from GitHub's `dev` branch once merged:

```powershell
git clone <path-or-URL-to-this-repo> --branch feature/backend-swap MCP-server-review
cd MCP-server-review
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe -m pip install -e ".[webmcp]"
venv\Scripts\python.exe -m pytest
```

Expected: `269 passed, 0 skipped`. Ports 8000, 8080, and 9000 must be free first.

**Run the experiments** (same prerequisites as above):

```powershell
venv\Scripts\python.exe experiments\webmcp\step4_comparison.py --sections identity,leak,isolation,invalid,addtool
venv\Scripts\python.exe experiments\webmcp\step4_comparison.py --sections timing --confirm-timing
venv\Scripts\python.exe experiments\backend_swap\e8_backend_swap.py
```

E1, E2's baseline, E4, and E6 need their own separate copies of this project outside it (per the methodology in `experiments/RESULTS.md`) - running them in this repository's own working copy is not supported and would contradict that methodology. **E8 is the one exception that's a single command**: it builds and tears down its own swap copy outside this repository automatically (default `../MCP-server-e8copy`, see `experiments/backend_swap/DESIGN.md`) - nothing to set up by hand first, and it asserts this repository's own `src/`/`config`/`tests` are unchanged before and after it runs.

**Note on the first command above**: `python -m venv venv` failed on this machine (`venv\Scripts\python.exe` was never created - a non-Windows Python, e.g. an MSYS2/UCRT64 one, took priority on `PATH`); `py -3.12 -m venv venv` worked. This was found by actually running the commands in a fresh sibling clone (`MCP-server-review-check`) during this review, not assumed - see the Installation section above, which already carried this exact fallback.

**Also found during this same check, not yet fixed (documentation only - see `experiments/RESULTS.md`'s E7 limitations)**: on a machine where git's global `core.autocrlf` is `true`, a fresh `git clone` silently converts `src/webmcp_site/exposed_tools.json`'s committed LF line endings to CRLF on checkout (its sibling `config/settings.json` is unaffected, since that file is already committed as CRLF) - this does not affect the application at all (JSON parsing doesn't care about line endings), but it does change the exact insertion/deletion counts `experiments/webmcp/step4_comparison.py`'s add-a-tool measurement reports for `exposed_tools.json` specifically (2/1 vs. 5/4), depending on the reviewer's own git configuration.

---

## 📌 Open Items

- No native-MCP bridge yet for Slack / Teams / Make (same shape n8n used before it got native `streamable-http` support).
- Cline, Windsurf, Zed, Genspark, Amazon Bedrock, Microsoft Copilot Studio, and ChatGPT are not yet connected — Copilot Studio and ChatGPT additionally require a public HTTPS tunnel, which doesn't exist yet.
- See `docs/research/client_connection_matrix.md` for which of the 9 connected clients/integrations are "documented, not verified" vs. verified with a real manual run.
