# Project Status Summary

Companion reference to `README.md` — intended as a factual source for the final project report. Last updated 2026-12-29.

---

## 1. Launcher-Managed Clients (`python -m mcp_sdk.launcher`)

All 7 clients are implemented and wired via `src/mcp_sdk/launcher/` (`detect.py` + one `wire_<client>.py` each). Entry point: `python -m mcp_sdk.launcher` (interactive menu), or `python -m mcp_sdk.launcher.wire_<client> [--dry-run]` directly. Every `run()` supports `--dry-run`.

- **Cursor** (`wire_cursor.py`) — Implemented. Live run executed for real: detected the app, opened it with the project folder, and fired the MCP-install deeplink in the browser. The deeplink is built programmatically from constants and verified to reproduce the original hardcoded value byte-for-byte.
- **VS Code** (`wire_vscode.py`) — Implemented. Live run executed for real against the actual `.vscode/mcp.json` (already matched the canonical shape) and launched `code` on the project folder. Idempotency and preservation of unrelated `servers` entries additionally verified via an isolated scratch test. **Remaining gap:** the Copilot Chat Agent Mode tool-call confirmation itself is a manual GUI step inside VS Code, not yet performed.
- **Goose** (`wire_goose.py`) — Implemented. Config-write logic verified for real against the actual `config.yaml` on this machine (already matched the canonical shape from a prior run of the old script), plus an isolated scratch test (fresh file, idempotency, preservation of unrelated providers/extensions). The final interactive `goose session` launch was intentionally **not** executed live (would block on an interactive chat session rather than exit cleanly).
- **Claude Desktop** (`wire_claude_desktop.py`, stdio-only) — Implemented. Live run executed for real: detected the app, confirmed `manifest.json` already up to date, ran `npx @anthropic-ai/mcpb validate` successfully, and opened the project folder in File Explorer. Self-healing of a stale `mcp_config.command` path was verified via an isolated scratch test (a synthetic stale manifest), not against a real stale file — the real manifest on this machine was already current.
- **LibreChat** (`wire_librechat.py`) — Implemented. Docker pre-flight fail-fast verified for real (Docker Desktop wasn't running during development, confirmed it exits cleanly with an actionable message). The `.env` / `librechat.yaml` / `docker-compose.override.yml` idempotent-write logic (including the Linux-only `extra_hosts` gating) was verified only in isolated scratch/tmp directories — never against the real `~/LibreChat` clone or a real `docker compose up`. **Remaining gap:** a full live run with Docker up.
- **Gemini CLI** (`wire_gemini_cli.py`, always offered) — Implemented. Live run executed for real against the actual `~/.gemini/trustedFolders.json`: found and fixed a genuinely stale pre-migration trust entry for this project (left over from before the ASCII-path move) while preserving it rather than deleting it, and added the correct current-path entry. The final `npx @google/gemini-cli` launch was intentionally not executed live.
- **n8n** (`wire_n8n.py`, always offered) — Implemented. Port-detection logic (`_port_open()`) verified both with synthetic sockets and against a real `core_api_mock` instance started specifically for this check. By design, this module **never** starts `core_api_mock`, `mcp_server`, or `n8n` itself — starting 3 concurrent long-running services from one script call risks leaving orphaned processes behind, so it only detects and prints the exact commands for whichever service is down.

**Explicitly "not yet live-verified" (carried over from README):**
- LibreChat — full `docker compose up` + running containers.
- VS Code — the Copilot Chat Agent Mode GUI tool-call check.

---

## 2. Thin Deprecation Wrappers (`scripts/setup_*.py`)

4 of the original 6 `scripts/setup_*.py` scripts are now thin wrappers delegating to their matching launcher module:

| Script | Delegates to |
|---|---|
| `scripts/setup_cursor.py` | `mcp_sdk.launcher.wire_cursor.run` |
| `scripts/setup_gemini_cli.py` | `mcp_sdk.launcher.wire_gemini_cli.run` |
| `scripts/setup_goose.py` | `mcp_sdk.launcher.wire_goose.run` |
| `scripts/setup_librechat.py` | `mcp_sdk.launcher.wire_librechat.run` |

Each prints a one-line deprecation note pointing at `python -m mcp_sdk.launcher`, then calls `run(dry_run="--dry-run" in sys.argv)` directly. `tests/test_thin_wrappers.py` confirms each wrapper's `run` is the literal same function object as its `wire_<client>.run` — not a reimplementation, so wrapper and launcher cannot silently drift apart.

**`scripts/setup_langchain.py` and `scripts/setup_llamaindex.py` remain separate, unconverted scripts.** They're library-integration setup scripts (LangChain / LlamaIndex), not among the 7 launcher-managed interactive clients — there is no `wire_langchain.py` / `wire_llamaindex.py` to delegate to, so they fall outside the `mcp_sdk.launcher` package as currently scoped.

There is no `scripts/setup_vscode.py`, `setup_claude_desktop.py`, or `setup_n8n.py` — those three clients only ever had a `docs/setup_<client>.md` guide, never a standalone script, so they exist only via the launcher.

---

## 3. Test Suite (`tests/`)

**71 tests across 9 files** (verified via a live `pytest` run — not 7 files, correcting an earlier miscount). Installed as the `dev` extra:

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest
```

| File | Tests | Covers |
|---|---|---|
| `test_detect.py` | 15 | `detect_all()` shape/order/`ALWAYS_OFFERED`; found/not-found branches for all 7 `detect_<client>()` functions |
| `test_wire_claude_desktop.py` | 7 | `manifest.json` idempotency, stale-path self-heal preserving user fields (`author`, `description`), fail-fast (not detected / missing venv), `--dry-run` opens nothing |
| `test_wire_cursor.py` | 4 | Deeplink reproduction (regression check against the original hardcoded value), fail-fast, `--dry-run` vs. live open behavior |
| `test_wire_gemini_cli.py` | 7 | `trustedFolders.json` idempotency + preservation of unrelated entries, fail-fast, dry-run skips credential/launch, live run injects the key only into the subprocess's `env` |
| `test_wire_goose.py` | 7 | `config.yaml` idempotency + preservation of unrelated providers/extensions, fail-fast, dry-run skips credential/launch, live run injects the key only into the subprocess's `env` |
| `test_wire_librechat.py` | 10 | `.env` / `librechat.yaml` / `docker-compose.override.yml` idempotency, secret-never-written-to-`.env` check, Linux-only `extra_hosts` gating, fail-fast on Docker not ready, dry-run touches nothing, live run never writes the literal secret to disk |
| `test_wire_n8n.py` | 7 | `_port_open()` against a real socket (closed → listening → closed), fail-fast, confirms it **never** starts any of the 3 required processes, browser-open only when n8n is already up and only outside dry-run |
| `test_wire_vscode.py` | 6 | `.vscode/mcp.json` idempotency + preservation of unrelated `servers` entries, fail-fast, dry-run doesn't launch `code` |
| `test_thin_wrappers.py` | 8 | Each wrapper's `run` is the same function object as its `wire_<client>.run`; importing a wrapper never triggers `run()` |

**Guaranteed by this suite:**
- Every `wire_<client>.py`'s idempotent file-write logic (create / no-op / preserve-unrelated-entries) is correct in isolation (`tmp_path`).
- `--dry-run` never writes a file, never resolves a credential, never starts a subprocess or opens a browser.
- Every fail-fast path (`detect_<client>()` reporting not-installed, missing venv) raises `SystemExit(1)` before any side effect.
- Secrets resolved via `mcp_sdk.auth` are only ever placed into a subprocess's `env` dict — never written to a config file, never left behind in `os.environ`.
- `scripts/setup_*.py` wrappers are structurally identical to calling their `wire_<client>.py` directly.
- No real system file (`manifest.json`, `~/.gemini/trustedFolders.json`, Goose's `config.yaml`, etc.) is modified by running the suite — confirmed by inspecting those files' actual contents/mtimes after a full test run.

**Explicitly out of scope (not covered by this suite):**
- Anything requiring a real external process/service: an actual `docker compose up` with running LibreChat containers, a real `goose session` / `npx @google/gemini-cli` interactive session, a real Claude Desktop extension install, a real Cursor/VS Code GUI launch.
- `mcp_sdk/client.py` and `mcp_sdk/auth.py` have no dedicated unit tests of their own — only exercised indirectly/manually (e.g. the real `resolve_api_key` checks performed during the `mcp` version investigation below).
- No CI matrix / non-Windows run; the Linux-only `extra_hosts` behavior is covered by mocking `platform.system()`, not by running on real Linux.

---

## 4. `mcp` / `llama-index-tools-mcp` Version Resolution

**Problem found:** neither `pyproject.toml` nor `requirements.txt` pinned a version for `mcp`, so a fresh install resolved to `mcp==2.4.1` — which breaks this project's own v1-era API usage:
- `mcp_server/main.py`: `from mcp.server.fastmcp import FastMCP` → `ModuleNotFoundError` (renamed to `mcp.server.mcpserver.MCPServer` in v2, which also dropped the `host` / `port` / `transport_security` constructor kwargs this project relies on for the LibreChat `host.docker.internal` DNS-rebinding fix).
- `src/mcp_sdk/client.py`: `from mcp.client.streamable_http import streamablehttp_client` → `ImportError` (renamed to `streamable_http_client` in v2).

**Resolution applied:**
- `pyproject.toml` and `requirements.txt`: `mcp` → `mcp==1.30.0`.
- `requirements.txt`: `llama-index-tools-mcp` → `llama-index-tools-mcp==0.4.8` — required because newer releases of that package declare `mcp<3,>=2.0.0`, which directly conflicts with pinning `mcp<2`. Version `0.4.8` declares `mcp<2,>=1.24.0` and `llama-index-core<0.15,>=0.13.0`, both satisfied without any further cascade (installed `llama-index-core` stayed at `0.14.26`).
- `langchain-mcp-adapters` was unaffected — it only declares `mcp>=1.24.0`, satisfied by either major version.

**Verification performed:**
- `pip check` — clean, no broken requirements, both before and after the pin.
- Import smoke tests confirmed working under `mcp==1.30.0`: `mcp.server.fastmcp.FastMCP`, `mcp.client.streamable_http.streamablehttp_client`, full `mcp_server.main` module import (including `FastMCP` construction with `TransportSecuritySettings`), `llama_index.tools.mcp`, and `mcp_sdk` itself.
- Full `tests/` suite (71 tests) re-run and passing after the pin — unaffected either way, since none of the suite exercises `mcp_sdk/client.py`'s MCP-protocol code paths directly.
- **Live end-to-end verification**: started `core_api_mock` and `mcp_server` (HTTP mode) for real under the pinned `mcp==1.30.0` (real PIDs, confirmed via `Get-NetTCPConnection` that ports 8000/9000 were listening). `mcp_sdk.client.McpClient.list_tools()` returned all 3 configured tools, and `call_tool("check_core_api_health")` returned real data from `core_api_mock` (`"message: Internal Core API Mock is running successfully!"`). Both processes were stopped cleanly afterward and both ports confirmed free.
- **`llama-index-tools-mcp==0.4.8` functional check** (beyond import): against the same live `mcp_server`, `llama_index.tools.mcp.aget_tools_from_mcp_url(...)` fetched all 3 tools as `FunctionTool` objects (names and descriptions matching `config/settings.json`), and calling `check_core_api_health` via `FunctionTool.acall()` returned the same real `core_api_mock` data through LlamaIndex's own tool-call mechanism (a `ToolOutput` with `isError=False`).

**Known gap, narrowed but not closed:** `llama-index-tools-mcp==0.4.8`'s `McpToolSpec` class-based interface and `include_resources=True` were not exercised — only the `aget_tools_from_mcp_url` → `FunctionTool.acall()` path was checked. This narrows the prior "import only" gap to a specific, smaller one, rather than closing it outright. The two still-open launcher-level gaps in Section 1 (LibreChat's Docker run, VS Code's Copilot Agent Mode GUI check) are unrelated to this verification and remain unchanged.
