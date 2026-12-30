# Client Verification Record

> **Note (added 2026-12-30): this is an earlier snapshot**, produced before the isolated-workspace fix (`docs/research/findings.md` #8) and the later manual-testing rounds (`docs/research/findings.md` #9). For the current, authoritative per-client status, see **[`client_connection_matrix.md`](client_connection_matrix.md)**; for the real manual-run transcripts and screenshots behind it, see **[`manual_runs/`](manual_runs/)**. This file's own content is kept as-is below, unchanged, for history.

Honest, evidence-based record of how far each of the 9 AI client integrations has actually been tested, for the M.Sc. final report. Produced 2026-12-29.

**No source code was changed, nothing was deleted, and nothing was committed or pushed while producing this record.** `git status --short` was empty before and after.

## Method

**Levels** (highest level with evidence is reported — never inferred or assumed):
- **L0** researched only
- **L1** config or script exists
- **L2** automated tests pass with mocks
- **L3** the client connected to the real local MCP server and listed the tools
- **L4** the client's AI model called a tool and used the real result in its answer

**Evidence** = a command output produced during this pass, an existing log, or the user's explicit confirmation. A document that says "done" is not evidence.

**L4 prompt used everywhere**: *"Check if the core API is healthy, then summarize the latest system status report."*

**Infrastructure started for this pass** (and stopped at the end — see below): `core_api_mock` on :8000 and `mcp_server` (streamable-http) on :9000, both under the pinned `mcp==1.30.0` venv.

```
core_api_mock: HTTP 200 at http://127.0.0.1:8000/
mcp_server:    port 9000 listening
mcp_sdk.client round trip: list_tools() -> ['fetch_system_text_report', 'fetch_system_image_metadata', 'check_core_api_health']
                call_tool('check_core_api_health') -> "message: Internal Core API Mock is running successfully!"
pytest tests/ -> 71 passed (fresh run, this pass)
```

Both processes were started via PowerShell with real PIDs captured (`Start-Process -PassThru` / `[System.Diagnostics.Process]::Start`, not Git Bash `$!`, which doesn't map to the real Windows PID in this environment) and stopped the same way at the end of this pass. Ports 8000 and 9000 confirmed free afterward. **LibreChat's own containers were already running before this pass started (see below) and were never touched.**

---

## Results table

| Client | Version | Transport | Level | Date | Evidence | Problem found | Missing for next level |
|---|---|---|---|---|---|---|---|
| Claude Desktop | 20.3155.2.0 (AppX) | stdio (MCPB extension) | **L2** | 2026-12-29 | `Get-AppxPackage` confirms install; `npx @anthropic-ai/mcpb validate manifest.json` → "Manifest schema validation passes!" (run today); `pytest tests/test_wire_claude_desktop.py` 7/7 passed today; manifest self-heal logic verified in isolation (tmp dir, prior session) | None blocking. One-time "Install Unpackaged Extension" click can't be scripted (no CLI/deeplink for this app) | Open the app, confirm the extension is installed and enabled, start a **new** chat, click the tools icon and confirm 3 tools listed (L3), then ask the L4 prompt |
| Cursor | 3.19.13 | streamable-http | **L2** | 2026-12-29 | `cursor --version` confirmed; `.cursor/mcp.json` present; `pytest tests/test_wire_cursor.py` 4/4 passed today; deeplink built programmatically and regression-tested byte-identical to the original; app + deeplink were actually opened on 2026-12-28 (approval prompt itself needs a human) | None | Open Cursor, approve the one-time server install prompt if not already approved, open the Agent/chat panel, confirm 3 tools listed (L3), then ask the L4 prompt |
| VS Code Copilot | 1.151.1 | streamable-http | **L2** | 2026-12-29 | `code --version` confirmed; `.vscode/mcp.json` content-verified correct (`servers` key, explicit `"type": "http"`); `pytest tests/test_wire_vscode.py` 6/6 passed today; `code <project>` actually launched on 2026-12-28 | None | Open Copilot Chat, switch to **Agent** mode, click the tools icon and confirm 3 tools listed (L3), then ask the L4 prompt |
| Gemini CLI | @google/gemini-cli 0.74.1 | streamable-http | **L2** | 2026-12-29 | `.gemini/settings.json` + `trustedFolders.json` correct (fixed a real stale pre-migration entry on 2026-12-28); `pytest tests/test_wire_gemini_cli.py` 7/7 passed today; **`gemini mcp list` run today printed `✓ generic-system: http://127.0.0.1:9000/mcp (http) - Connected`** — a real connection by the real client | `gemini mcp list` crashed on exit right after printing the successful status: `Assertion failed: !(handle->flags & UV_HANDLE_CLOSING), file src\win\async.c, line 94`, process exit code 127. Looks like Node/libuv teardown noise on Windows, not a connection failure — but recorded as-is | That command shows connection status, not tool *names*. Run `gemini` interactively, list/inspect its MCP tools (confirm 3 names) for full L3, then ask the L4 prompt |
| Goose | 1.45.0 | streamable-http | **L2** | 2026-12-29 | `config.yaml` content-verified correct; `pytest tests/test_wire_goose.py` 7/7 passed today; `goose run --help` confirms a non-interactive one-shot mode (`-t/--text`) exists | None | Run `goose run -t "<L4 prompt>"` yourself (needs your own configured key; this was **not** invoked here on purpose) — this single command gives L3 and L4 evidence together if it succeeds |
| n8n | not installed yet (`npx n8n` fetches latest on first run) | streamable-http | **L2** | 2026-12-29 | `pytest tests/test_wire_n8n.py` 7/7 passed today (confirms the launcher never auto-starts any of the 3 required processes, by design); `npx` present | n8n was not started — first run requires a one-time browser owner-account signup regardless, so starting it from the terminal wouldn't add verifiable evidence beyond what's already here | Start the 3 processes, complete the one-time signup, add an **MCP Client** node (URL `http://127.0.0.1:9000/mcp`, HTTP Streamable, no auth), run it once against a tool (L3). True L4 needs a separate **AI Agent** node + a Gemini credential inside n8n — not yet built or documented at all |
| LibreChat | v0.8.8-rc3 (running container) | streamable-http (Docker) | **L3** † | 2026-12-29 | Docker running (`detect_librechat()` confirms); containers already up (not started by this pass); `librechat.yaml` has `internal-system-bridge` registered correctly; reachable (`HTTP 200` at `:3080`); **container's own log from 2026-09-24 10:06:35 reads `[MCP][internal-system-bridge] Tool list changed; refreshed 3 tools` + `Successfully established connection`** — real evidence the actual LibreChat client connected and listed all 3 tools, via a `/api/mcp/:serverName/reinitialize` call | (1) Right now the live registry shows **0 tools** — its own auto-reconnect attempt at container startup (12:17:01 today) failed because `mcp_server` wasn't running yet at that moment; a fresh pick in the UI is expected to succeed now. (2) This running deployment was built by the **old** pre-launcher script, not `wire_librechat.py` — `docker-compose.override.yml` has no `GOOGLE_KEY` injection, so `wire_librechat.py`'s new keychain-injection path has never been exercised against a real `docker compose up`. (3) `admin-panel` container is crash-looping: `SESSION_SECRET must be set to at least 32 characters (got 0)` — unrelated to MCP, doesn't block chat | Log into LibreChat (http://localhost:3080), open a chat, pick `internal-system-bridge` from the server picker (confirms 3 tools fresh, today), select the Google endpoint (a real-length key is already configured there), ask the L4 prompt |
| LangChain | langchain-mcp-adapters 0.3.1, langgraph 1.3.6, langchain-google-genai 4.4.4 | streamable-http (library) | **L3** | 2026-12-29 | Run today, no LLM: `MultiServerMCPClient.get_tools()` → 3 tools; `tool.ainvoke({})` succeeded for **all 3** with real `core_api_mock` data | None — all 3 tools listed and called cleanly on the first attempt | Run `venv\Scripts\python.exe scripts\setup_langchain.py` yourself (needs `core_api_mock`+`mcp_server` running and your own Gemini key, typed only into that script's hidden prompt), then type the L4 prompt at its `>` chat prompt |
| LlamaIndex | llama-index-core 0.14.26, llama-index-tools-mcp 0.4.8, llama-index-llms-google-genai 0.12.1 | streamable-http (library) | **L3** | 2026-12-29 | Run today, no LLM: `aget_tools_from_mcp_url(...)` → 3 tools; `tool.acall()` succeeded for **all 3** with real `core_api_mock` data | None for the adapter itself. Noted for the record: `GoogleGenAI`'s constructor validates the API key **eagerly** — a deliberately invalid placeholder key raised a real `400 INVALID_ARGUMENT` immediately (confirmed today), so a bad key fails fast and clearly rather than hanging | Run `venv\Scripts\python.exe scripts\setup_llamaindex.py` yourself, same pattern as LangChain above, then type the L4 prompt |

† LibreChat's L3 evidence is real but not from today — see the Problem-found column. Today's state shows the connection is currently stale (0 tools) pending a routine reconnect the user can trigger in one click, now that `mcp_server` is reachable again.

---

## What I'm asking you to do next (manual steps, then report back)

Before any of these: start the two servers yourself (same commands the docs already use):
```powershell
venv\Scripts\activate
uvicorn src.core_api_mock.main:app --reload
```
```powershell
venv\Scripts\activate
$env:MCP_TRANSPORT = "streamable-http"
venv\Scripts\python.exe src\mcp_server\main.py
```

1. **Claude Desktop** — confirm the extension is installed/enabled, start a new chat, screenshot the tools icon showing 3 tools, then ask the L4 prompt and screenshot the answer.
2. **Cursor** — open the project, approve the server if prompted, screenshot the tools list, ask the L4 prompt, screenshot the answer.
3. **VS Code Copilot** — Agent mode, screenshot the tools list, ask the L4 prompt, screenshot the answer.
4. **Gemini CLI** — run `npx @google/gemini-cli`, confirm/list its MCP tools, ask the L4 prompt, screenshot the answer.
5. **Goose** — run `goose run -t "Check if the core API is healthy, then summarize the latest system status report."` yourself and send me the output (or a screenshot).
6. **n8n** — start it, finish the one-time signup, add the MCP Client node, run a tool once; screenshot the result. (True L4 there needs a new AI Agent node + your own Gemini credential inside n8n — tell me if you want that built next.)
7. **LibreChat** — log in at http://localhost:3080, pick `internal-system-bridge` in a chat, screenshot the tools list, ask the L4 prompt, screenshot the answer.
8. **LangChain / LlamaIndex** — run `scripts\setup_langchain.py` and `scripts\setup_llamaindex.py` yourself (your Gemini key stays in your own terminal, never pasted to me), type the L4 prompt at each one's `>` prompt, screenshot each answer.

## Screenshots to take

Each screenshot must show the tool call and its result, and must not show any API key or personal detail.

- `docs/research/screenshots/claude_desktop_tools_list.png`
- `docs/research/screenshots/claude_desktop_l4_answer.png`
- `docs/research/screenshots/cursor_tools_list.png`
- `docs/research/screenshots/cursor_l4_answer.png`
- `docs/research/screenshots/vscode_tools_list.png`
- `docs/research/screenshots/vscode_l4_answer.png`
- `docs/research/screenshots/gemini_cli_tools_list.png`
- `docs/research/screenshots/gemini_cli_l4_answer.png`
- `docs/research/screenshots/goose_l4_answer.png`
- `docs/research/screenshots/n8n_tools_list.png`
- `docs/research/screenshots/n8n_tool_run_result.png`
- `docs/research/screenshots/librechat_tools_list.png`
- `docs/research/screenshots/librechat_l4_answer.png`
- `docs/research/screenshots/langchain_l4_answer.png`
- `docs/research/screenshots/llamaindex_l4_answer.png`
