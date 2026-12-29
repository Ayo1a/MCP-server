# Design: Gated-Access Demo

Status: **approved with 12 changes**, implementation in progress. Written 2026-12-29. This file is the verbatim design message sent in chat, saved on request so nothing is lost or summarized, plus the approved corrections appended below verbatim.

---

## Approved changes (sent after the design below, verbatim)

The design is approved with these changes:

1. URL safety: `quote(value, safe="")` does not encode dots. Tested: the value `".."` reaches `/api/v1/` instead of the article route. Reject path values that are empty, `"."` or `".."`, or that contain `"/"` or `"\"`, before sending the request. Add tests for this.
2. Tests must also go through the real MCP server, not only core_api_mock. Use McpClient over streamable-http and over stdio with: free, subscriber, no key, unknown key. Add two McpClient connections with different keys and many parallel calls. Check with the leak markers.
3. Over HTTP, a missing X-API-Key header means no key. Never fall back to the server's MCP_API_KEY environment variable. That variable is only for stdio. Add a test.
4. Search matches only title, summary and section, never the body. Otherwise a search reveals the content of closed articles. Add a test.
5. `call_endpoint()` expects a flat JSON object. Make sure search results (a list) and errors return readable text and do not crash.
6. Cursor and any client that reads the key from an environment variable: if the app is already open, a new launch may not pass the variable. Detect this or tell the user to close the app fully first. The Cursor deeplink must carry the same header setting. If no key arrives, the user must be able to see that they are on the free tier, so add the current tier to the article response.
7. Do a real check for every client, not only Cursor, before claiming that its key mechanism works. Until then mark it "documented, not verified".
8. Put the LangChain and LlamaIndex adapters in `src/mcp_sdk/integrations/`, not in `launcher/`. Make their packages optional dependencies. For LlamaIndex, pass the header through `BasicMCPClient(url, headers=...)`.
9. Some existing tests check the old config shape and the old Cursor deeplink. You may update only those expected values. List every changed test and why. Do not remove or weaken any test.
10. `demo_keys.json` may be in git because the keys are fake. Say so in the file's documentation, and state that a real system would keep keys only on the data provider's side.
11. Correction for the docs: in `llama-index-tools-mcp` 0.4.8, `aget_tools_from_mcp_url` uses `McpToolSpec` internally, so `McpToolSpec` was exercised. Only `include_resources=True` was not.

Work in small local commits, no push. Run the full test suite after each step. Stop and tell me if something in the design turns out not to work.

12. Save all test evidence in `docs/research/test_results/`. For every full test run save the complete `pytest -v` output and a JUnit XML file. Name them by date and short commit hash, and never overwrite an earlier run. Before you change any code, first save one run of the current 71 tests as the baseline. Add a `README.md` there with a table: date, commit, passed, failed, command. Never save keys. Then commit `docs/research/` locally, no push.

### Further corrections during implementation (Step D checkpoint)

- Before changing any real config file on the user's machine (Goose, Gemini CLI, LibreChat, Claude Desktop, Cursor, VS Code), save a dated backup copy next to it, outside git, and list the backup paths.
- Do not run `docker compose`, restart containers, or close an open app without asking first.
- The end-to-end tests are skipped when ports 8000 or 9000 are in use. Every saved test run must report the skipped count too; a run counts as complete only when it has 0 skipped.

---

This is a large request with many moving parts. Per your instruction, I will not write any code yet — let me first do the necessary research (reading the installed `mcp` library, and investigating the LlamaIndex hang) so the design is grounded in facts rather than guesses, then present the design for your approval.

(Research performed before writing this design, not guessed:
- Read the installed `mcp==1.30.0` source to confirm how `FastMCP`'s `Context` object exposes per-request HTTP headers, and that this is `contextvars`-isolated per call.
- Read `mcp`'s tool-schema builder to confirm it derives a tool's JSON schema from `inspect.signature(fn)`, which respects a manually-set `fn.__signature__` — the mechanism needed for settings.json-declared parameters without one Python function per tool shape.
- Checked `streamablehttp_client`'s and `StdioServerParameters`' real signatures to confirm both already accept `headers`/`env`.
- Read `GoogleGenAI`'s and `FunctionAgent`'s code paths to investigate the LlamaIndex hang.
- Searched official docs/forums for Cursor, VS Code, Gemini CLI, Goose, Claude Desktop's MCPB manifest, and LibreChat's `librechat.yaml`, specifically for how each supports a custom header or env var for an MCP server without writing the real secret into a git-tracked file.)

## Design: Gated-Access Demo (for approval)

### 1. Mock article data
New file `src/core_api_mock/articles.json` — ~30 invented articles, fields exactly as you specified: `id, title, section, date, summary, body, access`. No real outlet name used anywhere (I won't invent a fake one either — just untitled "articles"). Every `access: "subscriber"` article's `body` contains a unique marker `LEAK-MARKER-<id>` (e.g. `LEAK-MARKER-art-014`), so a leak is both detectable (`grep LEAK-MARKER`) and traceable to the exact article.

### 2. Demo keys
New file `config/demo_keys.json`:
```json
{"free": "demo-free-key-001", "subscriber": "demo-subscriber-key-001"}
```
Single source of truth — read by `core_api_mock` (to validate) and by the launcher (to offer a free/subscriber pick). Missing/unknown key → treated as `"free"` tier, in `core_api_mock` only (no separate allow-list needed).

### 3. Two new Core API endpoints (in `core_api_mock/main.py`)
- `GET /api/v1/articles/search?q=<text>` — returns matching articles' `id/title/section/date/summary/access` (never `body`) for **everyone**, regardless of key. (Search results are teasers everywhere; this matches real paywalls and keeps gating logic in one place — the get-by-id endpoint.)
- `GET /api/v1/articles/{id}` — reads `X-API-Key` header, resolves tier via `demo_keys.json`. Free article → full record to anyone. Subscriber article → full record only if tier is `subscriber`; otherwise `{id, title, summary, access, message: "subscription required"}`, **body never included in the response at all** (not redacted after the fact — never fetched into the response in the first place, so there's nothing to accidentally leak).

### 4. Key forwarding through the MCP server (`mcp_server/main.py`)
Verified today by reading the installed `mcp==1.30.0` source (not guessed):
- A tool function can declare a `ctx: Context` parameter; FastMCP auto-injects it and **excludes it from the public tool schema** (callers/LLMs never see or supply it).
- `ctx.request_context.request` is the real Starlette `Request` for *that specific call* — accessible via a `contextvars.ContextVar`, which is async-task-local. This is what guarantees "one connection can never use another connection's key": each HTTP call gets its own isolated context, not a shared global.
- Streamable-http: read `ctx.request_context.request.headers.get("x-api-key")`.
- stdio: `ctx.request_context.request` is `None` (no HTTP involved) → read `os.environ.get("MCP_API_KEY")` once (single caller per process, so this is safe).
- `call_endpoint()` forwards whatever key it resolved as `X-API-Key` on its own call to `core_api_mock`. The key is never logged, never put in a tool's text output, never put in an error message (errors stay generic, e.g. `"Error communicating with Core API"` with no header dump).

### 5. Parameterized tools in `config/settings.json`
New optional field per tool:
```json
{
  "name": "get_article",
  "description": "...",
  "endpoint_url": "http://127.0.0.1:8000/api/v1/articles/{id}",
  "parameters": [{"name": "id", "type": "string", "description": "Article id", "required": true}]
}
```
`make_tool()` builds each tool function dynamically: a generic `async def tool_fn(ctx: Context, **kwargs)` body, with `tool_fn.__signature__` set to a `Signature` built from the declared `parameters` list (verified today: `mcp`'s schema builder uses `inspect.signature(fn)`, which respects a manually-set `__signature__` — this is exactly how FastAPI-style frameworks do dynamic schemas, not a hack). URL building: any declared parameter matching a `{name}` placeholder in `endpoint_url` is substituted via `urllib.parse.quote(value, safe="")`; every other declared parameter is appended as a query string via `urllib.parse.urlencode`. Both are stdlib percent-encoding — a value like `../../x` or `http://evil` becomes a harmless opaque string, it cannot change the host or path structure. **Adding a tool is still a JSON-only edit**, parameterized or not.

### 6. `McpClient` key support (`mcp_sdk/client.py`)
`McpClient.http(url, api_key=None)` passes `headers={"X-API-Key": api_key}` into `streamablehttp_client` (confirmed today: it already accepts a `headers` dict). `McpClient.stdio(command, api_key=None)` passes `env={**os.environ, "MCP_API_KEY": api_key}` into `StdioServerParameters` (confirmed today: `env` is a real field). Both are optional/backward compatible — omitting `api_key` behaves exactly as before.

### 7. Launcher UX and per-client key delivery
`cli.py` adds one prompt after picking a client: **"Use the free or subscriber demo key? [f/s]"** → looks up the value in `config/demo_keys.json`. This is a plain menu pick, not a secret — no keychain needed (these are intentionally fake, documented keys), easy to repeat to **switch keys** (re-run the launcher, pick the other letter, the wire module overwrites idempotently like everything else).

Researched today (official docs/forums), confirmed support for custom headers + keeping the real value out of any git-tracked file, via each client's **own documented mechanism**:

| Client | Mechanism | Real value lives in |
|---|---|---|
| Cursor | `.cursor/mcp.json` → `headers: {"X-API-Key": "${env:MCP_API_KEY}"}`, Cursor resolves `${env:...}` at load | OS env var, set by the launcher only for that `cursor` subprocess |
| VS Code | `.vscode/mcp.json` → top-level `inputs: [{type:"promptString", id:"mcpApiKey", password:true}]`, header references `${input:mcpApiKey}` | VS Code's own secret storage — **user types it into VS Code's own prompt once**, we can't pre-fill it |
| Gemini CLI | `.gemini/settings.json` → `headers: {"X-API-Key": "${MCP_API_KEY}"}` | OS env var (same pattern already used for its real Gemini key) |
| Goose | `config.yaml` extension → `headers: {"X-API-Key": ...}`, `env_keys: ["MCP_API_KEY"]` | OS env var, Goose substitutes it itself |
| Claude Desktop | `manifest.json` → new `user_config: {"demo_api_key": {"type":"string","sensitive":true,...}}`, referenced as `"${user_config.demo_api_key}"` in `mcp_config.env` | **OS keychain, written by Claude Desktop itself** — but the user must type it once into Claude Desktop's own extension-settings UI, we can't pre-fill it |
| LibreChat | `librechat.yaml` → `headers: {"X-API-Key": "${MCP_API_KEY}"}`; `docker-compose.override.yml` → `environment: MCP_API_KEY=${MCP_API_KEY}` placeholder, same pattern as the existing `GOOGLE_KEY` handling | `docker compose up` subprocess env only |
| n8n | **Cannot be pre-configured at all.** n8n has no git-tracked config file — workflows and credentials live in its own encrypted internal database behind a web UI, with no unauthenticated API to seed a credential before the one-time owner signup (which is itself an unavoidable manual step) | n8n's own encrypted credential store — user adds a "Header Auth" credential by hand |

One honest caveat found during research: Cursor's `${env:...}` header interpolation has open community bug reports about reliability on some builds. I'll still implement it (it's the documented mechanism) but will **live-verify it actually works on this machine's Cursor 3.19.13** before claiming it reached L3, not just assume the docs are accurate.

**LangChain/LlamaIndex adapters** (new, small): `mcp_sdk/launcher/adapters.py` (or similar) with `get_langchain_tools(url, api_key) -> list[BaseTool]` and `get_llamaindex_tools(url, api_key) -> list[FunctionTool]`, each just wrapping `MultiServerMCPClient`/`aget_tools_from_mcp_url` with the header/key threaded through. `scripts/setup_langchain.py` and `scripts/setup_llamaindex.py` get rewritten to call only these adapters (no direct MCP code), and both become reachable from the launcher menu as 2 more entries (so the launcher now lists 9 picks, not 7 — Gemini CLI/n8n stay `ALWAYS_OFFERED`, LangChain/LlamaIndex get their own always-offered-style entries since they're also just "run a script," no install to detect).

### 8. Tests
New `tests/test_core_api_gating.py` (real HTTP calls against a started `core_api_mock`, not mocks — matches your "tests against the real local mock and server" ask): free key, subscriber key, no key, unknown key, and two concurrent `httpx` clients using *different* keys at once (asserting neither sees the other's result) — this last one is the direct test for "never let one connection use another connection's key."

---

## The 3 bug fixes (small, separate from the above)

1. **LangChain raw content print** — `chat_loop`'s `print(result["messages"][-1].content)` is printing LangChain's modern content-**block list** (`[{'type': 'text', 'text': '...', 'id': 'lc_...'}]`), not a plain string — confirmed by re-checking my own earlier tool-call output, which had this exact shape. Fix: extract and print only the `text` fields, joined.

2. **LlamaIndex hang** — investigated without a real key (confirmed by reading `GoogleGenAI`'s and `FunctionAgent`'s code paths): **there is no timeout configured anywhere in the chain** — not on `GoogleGenAI` (no `http_options.timeout` set), not around `agent.run(...)` in the chat loop. Your symptom (2 tool calls succeed, then an indefinite wait) is consistent with the final LLM synthesis call simply never returning — which could be Gemini-side latency/"thinking" behavior on newer models, or a stalled connection; I can't tell which without reproducing it, and I won't guess further. Minimal fix per your instruction: wrap `agent.run(message)` in `asyncio.wait_for(..., timeout=90)`, catch `TimeoutError`, print a clear message ("No response from the model after 90s — this is not a tool-call failure, the first 2 tool calls succeeded; it's the model's final answer that didn't return") and let the loop continue. **I will not claim this fixes anything — only that it turns a silent hang into a clear, recoverable message. I'll ask you to re-run it with your key afterward.**

3. **`GOOGLE_API_KEY`/`GEMINI_API_KEY` ambiguity** — both scripts will explicitly set `os.environ["GOOGLE_API_KEY"] = api_key` (overwriting any stale value) right after the hidden prompt, before constructing the LLM, removing the ambiguity instead of relying on the library's own env-fallback order. No key is ever printed anywhere (confirmed: the existing "Both ... are set" message only names the env var, never its value).

---

**Nothing has been changed yet.** `mcp==1.30.0` stays, the 3 existing tools and all 71 tests stay untouched and passing, no deletions. Let me know if this design looks right, or what you want adjusted, before I start implementing.
