# Where the API key is stored in the MCP channel (per client)

Part of step 4's "key exposure" comparison row: WebMCP's key never
reaches the browser (verified by the automated tests in
`tests/test_webmcp_site.py` / `tests/test_webmcp_tools_browser.py`).
This file describes the equivalent fact for the MCP channel, separating
two different things for each client:

- **At rest** - where the key sits when nothing is running (a file, an
  OS keychain, nowhere at all because it's never persisted).
- **Delivery** - the mechanism that gets it from there into the actual
  request/process (an environment variable, an HTTP header, ...). An
  environment variable is usually delivery, not storage - the review
  that produced this file caught exactly that conflation for Claude
  Desktop, corrected below.

Every row is read from `docs/research/client_connection_matrix.md`
(the project's own authoritative, already-verified record - not
re-derived or guessed here) and, for Claude Desktop, cross-checked
directly against `manifest.json` and `wire_claude_desktop.py`'s own
docstring.

## Verification status - corrected

Of the 9 MCP clients this project wires up, **5 were verified
end-to-end with both the free and subscriber demo keys, through a real
manual run of the actual installed app**: **Cursor, Goose, Claude
Desktop, LangChain, and n8n** (`docs/research/client_connection_matrix.md`
line 7, with manual-run transcripts and screenshots linked per client
below; n8n's run was one fixed tool call through its "MCP Client" node,
with no AI model or agent involved - added 2026-12-30, after a real
manual run first found and this project fixed a bug where the launcher
menu silently dropped the chosen key for n8n, see
`docs/research/findings.md` #10). **LlamaIndex** was verified live, but
through its adapter directly in an automated run, not a manual chat
session with the installed app. **VS Code, Gemini CLI, and LibreChat
remain "documented, not verified"** - their key mechanism is read
correctly from each client's own documentation and this project's
config-writing code agrees with it, but no real run through the
installed app has confirmed it end-to-end. This file does **not** call
all 9 "tested" - only those 5 (plus LlamaIndex's automated verification)
have real evidence behind them.

## Claude Desktop - storage corrected (at rest vs. delivery)

**At rest**: the key is typed once into Claude Desktop's own extension
settings UI when installing/configuring the MCPB extension, and Claude
Desktop stores it itself in the OS's secret storage (Windows Credential
Manager on this machine) - confirmed against `manifest.json`, which
declares the field `sensitive: true`:

```json
"user_config": {
  "demo_api_key": {
    "type": "string",
    "sensitive": true,
    "required": false
  }
}
```

`sensitive: true` is Claude Desktop's own documented MCPB mechanism for
secrets - it is what causes Claude Desktop to keep the value in the OS
keychain rather than in the manifest or any plaintext config file. This
project's `wire_claude_desktop.py` never sees or stores the actual key
value; it only prints it once so the user has something to paste.

**Delivery**: at launch, Claude Desktop reads the key back out of its
own keychain and substitutes it into the `mcp_config.env` entry
`"MCP_API_KEY": "${user_config.demo_api_key}"` (also in `manifest.json`),
so the spawned `mcp_server` subprocess receives it as a plain
`MCP_API_KEY` environment variable - this is the delivery step, not
where the key is stored. `mcp_server/main.py`'s `_resolve_key()` reads
it from that subprocess's own environment (stdio path).

The earlier version of this file described only the environment
variable and called that "where the key is stored" - that conflated
delivery with at-rest storage. Fixed here.

## The other 8 clients: at rest vs. delivery, from client_connection_matrix.md

| Client | At rest | Delivery |
|---|---|---|
| Cursor | **Nowhere persisted.** Only ever an env var for the one `cursor` process the launcher spawns - starting Cursor any other way has no key at all. | `X-API-Key` header, value `${env:MCP_API_KEY}` declared in `<workspace>/.cursor/mcp.json` |
| VS Code | **VS Code's own secret storage** (not git-tracked) - the user pastes the key once into VS Code's own prompt the first time it connects. | `X-API-Key` header, `${input:mcpApiKey}` declared in `<workspace>/.vscode/mcp.json` |
| Gemini CLI | **Nowhere persisted.** Only an env var for the one `npx @google/gemini-cli` process the launcher spawns. | `X-API-Key` header, `${MCP_API_KEY}` in `<workspace>/.gemini/settings.json` |
| Goose | **Nowhere persisted.** Only an env var for the one `goose session` process the launcher spawns. | `X-API-Key` header, `${MCP_API_KEY}` in `config.yaml`'s `headers` + `env_keys` |
| LibreChat | **Nowhere persisted** by this project - only present in the environment of the one `docker compose up` subprocess the launcher runs; a plain `docker compose up` run outside the launcher has neither. | `X-API-Key` header, `${MCP_API_KEY}` in `librechat.yaml`; a placeholder only (no literal secret) in `docker-compose.override.yml` |
| n8n | **Nowhere persisted.** The launcher-generated Header Auth credential's value is the expression `={{$env.MCP_API_KEY}}`, never the literal key - n8n's own credential store (which *is* at-rest storage) only ever holds that four-character variable name. The literal key is only ever an env var for the one `n8n` process the launcher spawns, same as Cursor/Gemini CLI/Goose. (Updated 2026-12-30 - an earlier version of this row described the pre-automation manual-entry fallback as if it were the only mechanism; see `docs/setup_n8n.md` for that fallback, kept for if a future n8n version breaks the `$env` expression.) | `X-API-Key` header, value resolved from the credential's `$env` expression at request time |
| LangChain (library) | **Not stored anywhere.** Forwarded once via the `MCP_DEMO_API_KEY` env var set only for that one foreground `setup_langchain.py` subprocess. | Passed directly as a Python call argument to `mcp_sdk.integrations.langchain.get_langchain_tools(url, api_key=...)` → `X-API-Key` header - no config file involved |
| LlamaIndex (library) | **Not stored anywhere.** Same shape as LangChain - env var for one foreground subprocess only. | Passed directly to `mcp_sdk.integrations.llamaindex.get_llamaindex_tools(url, api_key=...)` → `BasicMCPClient(url, headers=...)` → `X-API-Key` header |

## Summary

- Across all 9 clients, `mcp_server` itself **never** stores any
  client's key anywhere persistent - every connection's key lives only
  in that one request's `X-API-Key` header (streamable-http, 8 of 9
  clients) or that one spawned process's environment (stdio, Claude
  Desktop only), read fresh by `_resolve_key()` each time.
- Only two clients persist the key anywhere **at rest** at all: Claude
  Desktop (OS keychain, written by Claude Desktop itself) and VS Code
  (VS Code's own secret storage). The remaining seven clients, including
  n8n (whose credential store holds only an `$env` expression, never the
  literal key), never persist the key
  anywhere - it exists only for the lifetime of one subprocess the
  launcher itself spawns, and has to be re-supplied the next time.
- Contrast with WebMCP: the key lives in `webmcp_site`'s in-memory
  `SESSIONS` dict (not persisted at rest anywhere either), keyed by a
  random session id; the browser holds only that session cookie, never
  the key itself.
