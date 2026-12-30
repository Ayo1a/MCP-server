# Where the API key is stored in the MCP channel (per client tested)

Part of step 4's "key exposure" comparison row: WebMCP's key never
reaches the browser (verified by the automated tests in
`tests/test_webmcp_site.py` / `tests/test_webmcp_tools_browser.py`).
This file describes the equivalent fact for the MCP channel - read
directly from each `src/mcp_sdk/launcher/wire_<client>.py` (and the two
library integrations under `src/mcp_sdk/integrations/`), not assumed.

## stdio transport (1 of 9 clients): Claude Desktop

Claude Desktop spawns `mcp_server` itself as a subprocess. The key is
stored as the `MCP_API_KEY` environment variable **on the `mcp_server`
process itself** - `wire_claude_desktop.py` writes it into the
generated `mcp_config.env` as `${user_config.demo_api_key}`, and
`mcp_server/main.py`'s `_resolve_key()` reads it directly from its own
process environment for stdio connections (`os.environ.get("MCP_API_KEY")`).
One connection per process, so this is safe for stdio specifically -
`mcp_sdk/client.py`'s own docstring states this is NOT used as an HTTP
fallback for exactly this reason (it would leak across connections if
it were).

## streamable-http transport (8 of 9 clients): Cursor, Gemini CLI, Goose, LibreChat, VS Code, n8n, LangChain, LlamaIndex

For every one of these, the key is **never** present in `mcp_server`'s
own environment. Each client instead holds the key as an environment
variable on **its own** process and forwards it fresh as an
`X-API-Key` HTTP header on every request; `mcp_server`'s `_resolve_key()`
reads it per-request from `ctx.request_context.request.headers`, never
from a shared/global value - so one connection's key can never leak
into another connection's request.

| Client | Where the key lives before the request | How it becomes the header |
|---|---|---|
| Cursor | `MCP_API_KEY` env var on Cursor's own process (`wire_cursor.py`: `env = {**os.environ, API_KEY_ENV_VAR: api_key}`) | Cursor's own config declares `"headers": {"X-API-Key": "${env:MCP_API_KEY}"}` |
| Gemini CLI | `MCP_API_KEY` env var on Gemini CLI's own process (`wire_gemini_cli.py`) | its settings entry declares `"headers": {"X-API-Key": "${MCP_API_KEY}"}` |
| Goose | `MCP_API_KEY` env var on Goose's own process (`wire_goose.py`) | its extension config declares the same `"${MCP_API_KEY}"` header, listed under `env_keys` |
| LibreChat | `MCP_API_KEY` env var on the LibreChat container's environment (`wire_librechat.py`) | `librechat.yaml`'s server entry declares `"headers": {"X-API-Key": "${MCP_API_KEY}"}` |
| VS Code | the key is typed into VS Code's own secret `inputs` prompt at connect time (`wire_vscode.py`) | its `mcp.json` entry declares `"headers": {"X-API-Key": "${input:...}"}` |
| n8n | entered manually into n8n's own UI (n8n has no git-tracked MCP config at all - see E1's finding of 0 connection fields) | n8n's HTTP Request / MCP node sends it as the `X-API-Key` header |
| LangChain (library) | `MCP_DEMO_API_KEY` env var read by this project's own setup script (`wire_langchain.py`) | `src/mcp_sdk/integrations/langchain.py`: `connection["headers"] = {"X-API-Key": api_key}` |
| LlamaIndex (library) | `MCP_DEMO_API_KEY` env var read by this project's own setup script (`wire_llamaindex.py`) | `src/mcp_sdk/integrations/llamaindex.py`: `headers = {"X-API-Key": api_key}`, passed to `BasicMCPClient(url, headers=headers)` |

## Summary

- Exactly one tested client (Claude Desktop) ever puts the key into
  `mcp_server`'s own process environment - and only because it also
  spawns that exact process itself (stdio, one caller per process).
- The other eight hold the key only on their own process/runtime and
  send it fresh as a per-request `X-API-Key` header over loopback HTTP;
  `mcp_server` itself never stores any client's key anywhere persistent.
- Contrast with WebMCP: the key lives in `webmcp_site`'s in-memory
  `SESSIONS` dict, keyed by a random session id; the browser holds only
  that session cookie, never the key itself, in any of the 9 cases.
