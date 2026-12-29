# 🛠️ MCP Server - Project Architecture & Context

This document serves as the single source of truth for the project's architecture, directory structure, and operational goals. It is designed to quickly bring the AI assistant up to speed at the beginning of each development session.

---

## 🎯 Project Ultimate Goal

To expand the company's data distribution channels and capabilities beyond conventional chat interfaces (such as Claude or ChatGPT apps) towards programmatic platforms, developer environments, and autonomous agents.

The core objective is to build a completely generic, configuration-driven infrastructure. This ensures that adding any new tool or function requires zero code changes and automatically propagates to all external consumption channels.

---

## 📁 Project Directory Structure

```text
MCP-SERVER/
│
├── .gitignore               # Ignores venv/, .venv/, __pycache__/, *.pyc, .env
├── README.md                # This document
├── requirements.txt         # Python dependencies (fastapi, uvicorn, mcp, httpx, pyyaml, llama-index-*, langchain-*)
├── pyproject.toml           # Packaging manifest for src/mcp_sdk
├── manifest.json            # Claude Desktop MCPB extension manifest ("internal-system-bridge")
├── test_mcp.py              # Standalone programmatic test script for the MCP server
│
├── .cursor/mcp.json          # Cursor MCP registration (streamable-http)
├── .vscode/mcp.json          # VS Code / Copilot Agent Mode registration (streamable-http)
├── .gemini/settings.json     # Gemini CLI MCP registration (streamable-http)
│
├── config/
│   └── settings.json        # Single source of truth: every tool's name, description, endpoint_url
│
├── docs/                     # One setup guide per client — see "Connected Clients" below
│   ├── setup_claude_desktop.md
│   ├── setup_cursor.md
│   ├── setup_n8n.md
│   ├── setup_gemini_cli.md
│   ├── setup_goose.md
│   ├── setup_vscode.md
│   ├── setup_llamaindex.md
│   ├── setup_langchain.md
│   ├── setup_librechat.md
│   └── project_status_summary.md   # Structured status report — see "Tests" and "Connected Clients" below
│
├── scripts/                  # One-command setup launchers, built on mcp_sdk
│   ├── setup_cursor.py
│   ├── setup_gemini_cli.py
│   ├── setup_goose.py
│   ├── setup_llamaindex.py
│   ├── setup_langchain.py
│   └── setup_librechat.py
│
├── tests/                     # pytest suite for src/mcp_sdk — see "Tests" below
│   ├── test_detect.py
│   ├── test_thin_wrappers.py
│   ├── test_wire_claude_desktop.py
│   ├── test_wire_cursor.py
│   ├── test_wire_gemini_cli.py
│   ├── test_wire_goose.py
│   ├── test_wire_librechat.py
│   ├── test_wire_n8n.py
│   └── test_wire_vscode.py
│
└── src/
    │
    ├── core_api_mock/        # Mock internal Core API (FastAPI) — port 8000
    │   └── main.py           # Fixed endpoints returning hardcoded mock data (text report, image metadata)
    │
    ├── mcp_server/            # Outer wrapper MCP server (FastMCP) — port 9000 / stdio
    │   └── main.py            # Loads config/settings.json, registers one tool per entry — no hardcoded tool functions
    │
    └── mcp_sdk/               # Shared client + credential helper + universal launcher
        ├── __init__.py        # currently empty — no public exports yet
        ├── client.py          # McpClient: one typed async client wrapping both stdio and streamable-http
        ├── auth.py            # resolve_api_key(): env var -> OS keychain (keyring) -> hidden prompt, never a file
        ├── errors.py
        └── launcher/          # python -m mcp_sdk.launcher — interactive setup for all 7 clients
            ├── __init__.py
            ├── __main__.py     # entry point for `python -m mcp_sdk.launcher`
            ├── cli.py          # menu + dispatch to wire_<client>.run(dry_run=...)
            ├── detect.py       # detect_<client>() for all 7 clients + detect_all()
            ├── wire_claude_desktop.py
            ├── wire_cursor.py
            ├── wire_gemini_cli.py
            ├── wire_goose.py
            ├── wire_librechat.py
            ├── wire_n8n.py
            └── wire_vscode.py
```

---

## ⚙️ How It Works

**Two processes, one config file:**

- `core_api_mock` (`:8000`) — a FastAPI backend simulating the company's real internal systems. Returns fixed, canned data. It has no concept of MCP and is never called directly by any external client.
- `mcp_server` (`:9000` or stdio) — a FastMCP wrapper (`mcp.server.fastmcp`, bundled in the official `mcp` package — **not** a separate `fastmcp` dependency). At import time it loads `config/settings.json` once and registers one MCP tool per entry via a generic `make_tool(endpoint_url)` factory. **Adding a tool is a one-line JSON edit — never a code change.**

**Transport is an environment variable, not a rewrite.** `MCP_TRANSPORT` selects:
- `stdio` (default) — the server is spawned as a subprocess by the client (Claude Desktop, MCP Inspector).
- `streamable-http` — the server listens on `MCP_HOST`:`MCP_PORT` (default `127.0.0.1:9000`) and serves the real MCP protocol at `/mcp`, for any client that connects over the network instead of spawning the process itself.

Both transports expose the exact same tools and the same backend — only *how* a client reaches the server changes.

`TransportSecuritySettings` explicitly allow-lists `127.0.0.1`, `localhost`, and `host.docker.internal` (all on `MCP_PORT`), so Dockerized clients such as LibreChat aren't rejected by the SDK's default DNS-rebinding protection.

**No authentication is configured anywhere yet.** Every client doc below states this explicitly. A shared-secret `X-API-Key` header (over full MCP/OAuth) is the intended design but is not implemented — see Open Items.

---

## 🔒 Dependency Pins

- **`mcp==1.30.0`** (v1 API, pinned). `mcp` 2.x is a breaking rewrite: `FastMCP` was renamed to `MCPServer`, `streamablehttp_client` was renamed to `streamable_http_client`, and `MCPServer`'s constructor dropped the `host`/`port`/`transport_security` kwargs that `mcp_server/main.py` relies on for the LibreChat `host.docker.internal` fix described above. Neither `pyproject.toml` nor `requirements.txt` pinned a version before this, so a fresh install could silently resolve to 2.x and break both `mcp_server/main.py` and `src/mcp_sdk/client.py` at import time. **Live-verified end-to-end**: with `core_api_mock` and `mcp_server` (HTTP mode) both running under this pin, `mcp_sdk.client.McpClient`'s `list_tools()` returned all 3 configured tools and `call_tool("check_core_api_health")` returned real data from `core_api_mock`.
- **`llama-index-tools-mcp==0.4.8`** (pinned down from its latest release) to satisfy `mcp<2` — newer releases of `llama-index-tools-mcp` require `mcp<3,>=2.0.0`. **Functionally verified** for the `aget_tools_from_mcp_url` → `FunctionTool.acall()` path: fetched all 3 tools live from a running `mcp_server` and successfully called `check_core_api_health` through LlamaIndex's own tool-call mechanism, getting back the same real `core_api_mock` data. `McpToolSpec`'s class-based interface and `include_resources=True` were not exercised.

`pip check` reports no broken requirements with both pins in place.

---

## 🔌 Connected Clients

Each client has its own guide in `docs/setup_<client>.md`. Status as of this sync:

| Client | Transport | Status |
|---|---|---|
| Claude Desktop | stdio (MCPB extension) | ✅ Done |
| Cursor | streamable-http | ✅ Done |
| Gemini CLI | streamable-http | ✅ Done |
| Goose | streamable-http | ✅ Done |
| n8n | streamable-http | ✅ Done |
| VS Code (Copilot, Agent Mode) | streamable-http | 🟡 Built, not yet live-verified |
| LlamaIndex | streamable-http (library) | ✅ Functionally verified (`aget_tools_from_mcp_url` → `FunctionTool.acall()`); `McpToolSpec`/`include_resources=True` not exercised |
| LangChain | streamable-http (library) | 🟡 Built, not yet live-verified |
| LibreChat | streamable-http (Docker) | 🟡 Built, not yet live-verified |

For Claude Desktop specifically: manual edits to `claude_desktop_config.json` **do not work** on the Microsoft Store build — it overwrites the file on launch. Use **Settings → Extensions → Install Unpackaged Extension**, pointed at this repo's `manifest.json`, instead.

`src/mcp_sdk` factors out what every `scripts/setup_<client>.py` launcher needs (one typed MCP client, one credential resolver) so each script doesn't hand-roll its own connection/auth boilerplate. It superseded an earlier `http_gateway` REST-bridge prototype for n8n, which is retired now that `mcp_server` speaks `streamable-http` natively.

---

## 🚀 Running Locally

**Terminal 1 — mock backend (always required):**
```powershell
venv\Scripts\activate
uvicorn src.core_api_mock.main:app --reload
```

**Terminal 2 — MCP server:**
```powershell
venv\Scripts\activate
mcp dev src/mcp_server/main.py          # stdio, via MCP Inspector

# or, for any HTTP-based client (n8n, Cursor, Gemini CLI, Goose, VS Code, LibreChat...):
$env:MCP_TRANSPORT = "streamable-http"
venv\Scripts\python.exe src\mcp_server\main.py
```

Then follow the relevant `docs/setup_<client>.md` guide.

---

## ✅ Tests

A `pytest` suite under `tests/` covers `src/mcp_sdk`: 71 tests across 9 files.

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest
```

Every test is isolated via `tmp_path`/`monkeypatch` — no real system file (`manifest.json`, `~/.gemini/trustedFolders.json`, Goose's `config.yaml`, ...) is ever modified, and no live interactive session (`goose session`, `npx @google/gemini-cli`, a real `docker compose up`) is ever launched. Coverage:

- `detect.py` contracts — `detect_all()`'s shape, and every `detect_<client>()`'s found/not-found branches.
- Idempotency, `--dry-run` safety, and fail-fast behavior on every `wire_<client>.py` launcher module.
- Runtime-only secret injection — credentials land only in a subprocess's `env`, never written to disk or left in `os.environ` afterward.
- Thin-wrapper delegation — each `scripts/setup_<client>.py`'s `run` is confirmed to be the exact same function object as its `mcp_sdk.launcher.wire_<client>.run`, so the two can't silently drift apart.

---

## 📌 Open Items

- Implement the `X-API-Key` middleware in front of `mcp_server`'s HTTP transport (decided, not built).
- Live-verify VS Code, LangChain, and LibreChat end-to-end.
- Fill out `src/mcp_sdk/__init__.py` (no public exports yet) and fold its dependencies (incl. `keyring`) into the root `requirements.txt`.
- No native-MCP bridge yet for Slack / Teams / Make (same shape n8n used before it got native `streamable-http` support).
- Cline, Windsurf, Zed, Genspark, Amazon Bedrock, Microsoft Copilot Studio, and ChatGPT are not yet connected — Copilot Studio and ChatGPT additionally require a public HTTPS tunnel, which doesn't exist yet.
