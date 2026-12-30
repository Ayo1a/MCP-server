# Project Status Summary

Companion reference to `README.md` — intended as a factual source for the final project report. Last updated 2026-12-30.

**This project is a demo of gated-access AI-tool integration, not a security system.** The gated content (30 invented articles) and the two demo keys (`config/demo_keys.json`) are fake and intentionally public; access is enforced only inside `core_api_mock`, a mock standing in for a real paid-content provider. See `README.md`'s warning section and `experiments/RESULTS.md`'s E5 analysis for what a real deployment would need instead.

---

## 1. Launcher-Managed Clients (`python -m mcp_sdk.launcher`)

**9 entries** are implemented and wired via `src/mcp_sdk/launcher/` (`detect.py` + one `wire_<client>.py` each, plus `cli.py`'s menu and demo-key prompt): the 7 original clients below, plus **LangChain** and **LlamaIndex** (library integrations added later - see Section 5). Entry point: `python -m mcp_sdk.launcher` (interactive menu), or `python -m mcp_sdk.launcher.wire_<client> [--dry-run]` directly. Every `run()` supports `--dry-run` and an `api_key` parameter (the chosen demo key, or `None`).

For the current, authoritative verification status of every one of the 9 entries (which are "documented, not verified" vs. confirmed with a real manual run, with evidence links), see **`docs/research/client_connection_matrix.md`** — that table supersedes the narrative below, which is kept for the implementation history.

- **Cursor** (`wire_cursor.py`) — Implemented, **verified with both demo keys** (manual run, `docs/research/manual_runs/2026-12-30_cursor_free_and_subscriber.txt`). Opens an isolated workspace folder outside this project (`src/mcp_sdk/launcher/workspace.py`), not the project folder — a mitigation added after a real bypass finding (`docs/research/findings.md` #8). Also now detects and warns about a stale user-level `mcp.json` entry that can silently block the install link, rather than editing that file itself (`docs/research/findings.md` #9d).
- **VS Code** (`wire_vscode.py`) — Implemented. Uses a top-level `inputs` prompt instead of `${env:VAR}` substitution, which is confirmed broken in current VS Code (`docs/research/findings.md` #5, microsoft/vscode#336232). Opens the same isolated workspace folder as Cursor.
- **Goose** (`wire_goose.py`) — Implemented, **verified with both demo keys** (manual runs, with all other Goose extensions disabled so the check specifically exercised MCP gating rather than Goose's own shell/file tools). A real run found Goose's `shell` tool can still reach this project's real folder from the isolated workspace by listing running processes and following a command line back to it (`docs/research/findings.md` #8, #9a) — stated explicitly as not a security boundary.
- **Claude Desktop** (`wire_claude_desktop.py`, stdio-only) — Implemented, **verified with both demo keys** (manual run). A real run found the subscriber key sometimes only takes effect after being retyped and saved a second time in the extension's settings UI - cause not determined (`docs/research/findings.md` #9e).
- **LibreChat** (`wire_librechat.py`) — Implemented. The launcher runs `docker compose up -d` itself with `GOOGLE_KEY`/`MCP_API_KEY` set in that one subprocess's environment.
- **Gemini CLI** (`wire_gemini_cli.py`, always offered) — Implemented. Settings/trust are now written into the isolated workspace folder, not this project's own `.gemini/settings.json` (which still exists for manual, non-launcher use).
- **n8n** (`wire_n8n.py`, always offered) — Implemented, **verified with both demo keys** (manual run through the real launcher menu and the real browser UI, one fixed tool call via the "MCP Client" node, no AI model or agent involved). Has no git-tracked config file at all - the launcher instead generates a workflow + Header Auth credential (value: an `={{$env.MCP_API_KEY}}` expression, never a literal key) and imports both via the n8n CLI, then starts n8n itself in the foreground with the key in that one process's own environment. A real manual run through the launcher menu first found a bug where the chosen key never reached n8n at all - fixed in `cli.py` (`docs/research/findings.md` #10). By design, this module never starts `core_api_mock` or `mcp_server` - those two must already be running.

---

## 2. Thin Deprecation Wrappers (`scripts/setup_*.py`)

6 of the original scripts are thin wrappers delegating to their matching launcher module:

| Script | Delegates to |
|---|---|
| `scripts/setup_cursor.py` | `mcp_sdk.launcher.wire_cursor.run` |
| `scripts/setup_gemini_cli.py` | `mcp_sdk.launcher.wire_gemini_cli.run` |
| `scripts/setup_goose.py` | `mcp_sdk.launcher.wire_goose.run` |
| `scripts/setup_librechat.py` | `mcp_sdk.launcher.wire_librechat.run` |

Each prints a one-line deprecation note pointing at `python -m mcp_sdk.launcher`, then calls `run(dry_run=...)` directly. `tests/test_thin_wrappers.py` confirms each wrapper's `run` is the literal same function object as its `wire_<client>.run`.

**`scripts/setup_langchain.py` and `scripts/setup_llamaindex.py` are no longer standalone** — they now call only `mcp_sdk.integrations.{langchain,llamaindex}.get_{langchain,llamaindex}_tools()` (see Section 5) and read the gated-access demo key from the `MCP_DEMO_API_KEY` env var the launcher sets for them, while still independently asking for a Gemini API key of their own (a different, non-demo credential).

There is no `scripts/setup_vscode.py`, `setup_claude_desktop.py`, or `setup_n8n.py` — those three clients only ever had a `docs/setup_<client>.md` guide, never a standalone script.

---

## 3. Test Suite (`tests/`)

**184 tests across 16 files** (dated, hashed evidence for every full run saved in `docs/research/test_results/`, tracked in that folder's `README.md`). Installed as the `dev` extra:

```powershell
venv\Scripts\python.exe -m pip install -e ".[dev]"
venv\Scripts\python.exe -m pytest
```

Beyond the original 9 launcher/detect-focused files, the suite now also covers:

| File | Covers |
|---|---|
| `test_core_api_gating.py` | Real HTTP tests against a running `core_api_mock`: free/subscriber/no-key/unknown-key, `key_status` correctness, search never exposing body text |
| `test_mcp_server_tools.py` | `build_url()`'s path-traversal rejection, key resolution (`_resolve_key`), unit-level |
| `test_mcp_client_gating_e2e.py` | Real end-to-end gating over both transports: free/subscriber/no-key/unknown-key, an HTTP missing header never falling back to the stdio env var, an undeclared extra tool argument never changing the resolved tier, and concurrent different-key connections never crossing over |
| `test_integrations_e2e.py` | `get_langchain_tools`/`get_llamaindex_tools` against a real running server: tool count, free-vs-subscriber gating through each library's own tool-call interface |
| `test_setup_scripts.py` | The LangChain/LlamaIndex script fixes: raw content-block formatting, the LlamaIndex timeout mitigation, the demo-key env var |
| `test_wire_langchain.py` / `test_wire_llamaindex.py` | Same pattern as the other `wire_<client>.py` tests, for the two library integrations |

Some end-to-end tests (`test_mcp_client_gating_e2e.py`, `test_integrations_e2e.py`, `test_core_api_gating.py`) start real `core_api_mock`/`mcp_server` subprocesses and are **skipped, not failed**, if ports 8000/9000 are already in use — a run only counts as complete when it reports 0 skipped.

**Guaranteed by this suite** (unchanged from before, still holds): every `wire_<client>.py`'s idempotent file-write logic is correct in isolation; `--dry-run` never writes a file, resolves a credential, starts a subprocess, or opens a browser; secrets resolved via `mcp_sdk.auth` only ever land in a subprocess's `env`, never on disk; no real system file is modified by running the suite.

**Explicitly out of scope:** an actual `docker compose up` with running LibreChat containers, a real `goose session`/`npx @google/gemini-cli`/Cursor/VS Code GUI launch (covered instead by the manual runs in `docs/research/manual_runs/`), no CI matrix / non-Windows run.

---

## 4. `mcp` / `llama-index-tools-mcp` Version Resolution

Unchanged from the original investigation - `mcp==1.30.0` and `llama-index-tools-mcp==0.4.8` remain pinned in `pyproject.toml` and `requirements.txt`, `pip check` is clean, and the v1/v2 API break (`FastMCP`→`MCPServer`, `streamablehttp_client`→`streamable_http_client`) is documented in `docs/research/findings.md` #2. **Additionally reproduced since**, independently, as part of the M.Sc. experiments: `experiments/e6_ablation.py`'s 5th ablation installs `mcp` with no version pin in a fresh temporary venv and gets the exact same break, down to the library's own suggested-fix text in the error message.

`McpToolSpec`'s class-based interface was confirmed, during the gated-access design review, to already be exercised internally by `aget_tools_from_mcp_url` in this version - only `include_resources=True` remains untested.

---

## 5. Gated-Access Demo (added after the original launcher work)

- `src/core_api_mock/articles.json`: 30 invented newspaper articles, 15 free / 15 subscriber-only. Every subscriber body is prefixed with `LEAK-MARKER-<id>`, used throughout testing to detect any accidental leak.
- `config/demo_keys.json`: two fake, public demo keys (`free`, `subscriber`) - the file's own `note` field states this is not how a real system would store keys.
- `core_api_mock/main.py`: `_resolve_tier()` is the single gating check (missing/unknown key → free tier; exact match on the subscriber key → subscriber tier). `_resolve_key_status()` separately reports `none`/`unknown`/`valid` without affecting access - added after a real finding that a wrong or not-yet-applied key was indistinguishable from the free tier (`docs/research/findings.md` #9e).
- `mcp_server` itself enforces no gating - it forwards whichever key a caller supplies (header over HTTP, `MCP_API_KEY` env var over stdio - the latter never used as an HTTP fallback) and relays whatever `core_api_mock` returns.
- `src/mcp_sdk/integrations/{langchain,llamaindex}.py`: thin adapters so LangChain/LlamaIndex can forward a demo key as a header too, added as two more launcher entries (Section 1).
- Full approved design, with all correction batches, is recorded verbatim in `docs/research/gated_access_design.md`.

---

## 6. M.Sc. Results-Chapter Experiments (`experiments/`)

A separate body of work from the gated-access demo above: measured experiments answering the thesis's research questions (integration effort, access-control coverage under adversarial conditions, performance cost, scaling to up to 100 tools, a theoretical backend-replacement analysis, and a 5-component ablation). See `experiments/RESULTS.md` for setup, results, charts, and stated limitations for each. Experiments needing a code change ran in separate copies of this project outside it - this project's own `src/`, `config/`, `scripts/`, and `tests/` were never modified by that work.
