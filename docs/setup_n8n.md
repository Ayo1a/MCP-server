# Client Setup: n8n

How to connect n8n to this project's MCP server over HTTP, with as few manual steps as possible.

Unlike Claude Desktop (which spawns the server itself over stdio), n8n is a networked client — it connects to the server over HTTP instead. This required one small server-side change (already in place, see below), plus - as of this version - a dedicated launcher step, since n8n has no config file of its own to template the way every other client here does; workflows and credentials live in n8n's own database, reachable only through its CLI.

## 1. Server-side change: enable HTTP transport (already done)

`src/mcp_server/main.py` reads its transport from the `MCP_TRANSPORT` env var, defaulting to `stdio` (so Claude Desktop / MCP Inspector are unaffected). `settings.json` still defines every tool exactly as before — this only adds a second way to *reach* the same server, it doesn't change what it exposes.

## 2. One-time: install n8n (a real, pinned, ~2 GB download)

```powershell
npm install n8n@2.49.9 --prefix "$env:USERPROFILE\Documents\ai_demo_n8n"
```

This installs n8n **once**, into a dedicated folder outside this repository (confirmed by hand: 2,034 MB on disk) — never a bare `npx n8n` on every run, which re-downloads a large dependency tree each time it isn't already warm in npx's own cache (and that cache has been seen to fail its own cleanup on Windows). The launcher below checks for this install and tells you the exact command above if it isn't there yet — it never runs this large download itself.

**Known limitation of this pinned version**: n8n itself prints, both during `npm install` and again at `n8n start`, that running it this way — outside a container — is deprecated and that only the official Docker image continues to receive full support (this npm package still receives security fixes). This project still installs it this way on purpose: a one-off local demo on Windows is simpler without also standing up Docker for it, and the pinned version (2.49.9) is confirmed working end-to-end for everything this project needs from it (see below). This is disclosed here as a real limitation of the chosen setup, not fixed by switching to Docker, since the manual, non-containerized install is itself a deliberate choice for this demo.

## 3. Run the two servers this needs, each in its own terminal

**Terminal 1 — mock backend:**
```powershell
venv\Scripts\activate
uvicorn src.core_api_mock.main:app --reload
```

**Terminal 2 — MCP server, in HTTP mode** (PowerShell — env vars need their own line, unlike bash):
```powershell
venv\Scripts\activate
$env:MCP_TRANSPORT = "streamable-http"
venv\Scripts\python.exe src\mcp_server\main.py
```
Confirm it logs something like `Uvicorn running on http://127.0.0.1:9000` — the actual MCP endpoint is `http://127.0.0.1:9000/mcp`.

## 4. Run the launcher

```powershell
venv\Scripts\python.exe -m mcp_sdk.launcher
```
Pick n8n, and choose a demo key (free/subscriber/none) when prompted, same as every other client here.

The launcher:
- Confirms both servers above are actually up — **it stops with the exact commands to start whichever is down**, rather than continuing on regardless (unlike this project's other launcher entries for general-purpose agents, n8n has no separate "manual steps still required to connect" state to fall through to).
- Confirms n8n is installed (step 2) — stops with the exact install command if not.
- Generates a workflow (`Manual Trigger` → `MCP Client`, calling `get_article` with the closed "City Council Approves Budget for Bike Lane Expansion" article, `art-004` — the same one used throughout this project's manual client runs) and a Header Auth credential, into the same isolated workspace folder the general-purpose-agent clients use (`~/Documents/ai_demo`) — never this repository.
- Imports both via the n8n CLI (`import:credentials`, then `import:workflow`). Both use a fixed ID, so running the launcher again — even with a different key — re-imports the same two rows rather than creating duplicates (confirmed by hand: n8n's own import commands overwrite a matching ID, never duplicate it).
- Starts n8n itself, in the foreground, with the chosen demo key set only in that one process's own environment (`MCP_API_KEY`) — exactly like this launcher does for Goose's Gemini key. **Ctrl+C here stops n8n.**
- The credential's value is an **expression**, `={{$env.MCP_API_KEY}}` — never the literal key — resolved from that same process environment. The generated credential file itself only ever contains that four-character variable name, never a real key, in every mode including `--dry-run`.
- Binds only to `127.0.0.1` (`N8N_LISTEN_ADDRESS`/`N8N_HOST`), uses its own data folder (`N8N_USER_FOLDER`, under the same install directory from step 2 — never any other n8n data folder on the machine, never this repository), and has telemetry/version-check calls turned off.

**One real security trade-off, stated plainly**: making the `$env` expression above actually resolve required setting `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` for this n8n process — confirmed by hand that without it, the credential silently resolves to nothing (the tool call still runs, just as the free tier, with no error) rather than failing loudly. With it set, for as long as *this* process runs, any expression or Code node in *any* workflow in *this* n8n instance can read any environment variable the process can see — not scoped to just this one credential. It is set only in this one subprocess's own environment, never system-wide and never written to a file, and this instance's data folder has no other real workflows or secrets in it.

## 5. First run only: create the local n8n account, then click Execute

Open `http://127.0.0.1:5678`. The very first time, n8n asks you to create a **local-only** owner account (name, email, a password you choose) — the launcher never does this for you, and nothing about it leaves your machine. After that, open the **"internal-system-bridge demo"** workflow the launcher imported, and click **Execute** on the **MCP Client** node (or run the whole workflow from the Manual Trigger).

A successful result shows the article's fields, including `caller_tier` and `key_status` - `caller_tier: subscriber` and the article's `LEAK-MARKER-art-004` in its `body` confirm the subscriber key reached `mcp_server` correctly; `caller_tier: free` with no `LEAK-MARKER` (just a `message: "subscription required"`) confirms the free key (or no key) did too.

## If the automated key delivery doesn't work (fallback)

The `$env` expression above was confirmed working against the pinned n8n version this project targets (2.49.9). If a future version changes this behavior, the fallback is one manual step, with no code or file ever touching the literal key: leave `authentication` as `none` on the MCP Client node, start n8n via the launcher as usual, then add a Header Auth credential by hand in n8n's own UI (Name: `X-API-Key`, Value: the real key, pasted directly into n8n's own credential form) and attach it to the node. This project's `docs/research/client_connection_matrix.md` already describes n8n's credential storage this way for exactly this reason: n8n's own encrypted credential store, with no launcher-side mechanism to pre-fill it.

## About the MCP Client node (not "MCP Client Tool")

n8n ships two related nodes. **"MCP Client Tool"** is a sub-node meant to be wired into an **AI Agent** node, which decides which tool to call from free text using an LLM - not used here, since no AI model is in scope for this client. **"MCP Client"** (what the launcher generates) is described by n8n's own source as a "Standalone MCP Client" - it runs like any ordinary node, with a fixed tool name and fixed input, no agent or model involved at all. As of 2.49.9 it has no separate "Operation" selector (older n8n versions, and this document before this change, described one) - selecting a tool and running the node is the only thing it does.

## Using the returned data in a workflow

The MCP Client node's output becomes the input of whatever node you connect after it, exactly like any other n8n node:

```
Trigger → MCP Client (call a tool) → [do something with the result]
```

- **Transform it**: `Edit Fields` (Set) or `Code` node to reshape/extract parts of the result.
- **Branch on it**: an `IF` node — e.g. "if `caller_tier` is `subscriber`, continue; otherwise alert."
- **Send it somewhere**: `Send Email`, `Slack`, `Google Sheets`, `HTTP Request`, etc. — reference the tool's output via an expression (check the node's own output panel for the exact field path - its result is nested under `content`, as a text block, per the node's "Standalone MCP Client" output shape).
- **Automate it**: swap the `Manual Trigger` for a `Schedule Trigger` (poll periodically) or `Webhook Trigger` (run on demand from an external call).

This is plain automation — no AI Agent required. An AI Agent + LLM is only needed if you want a model to *decide which tool to call* from free text; for a fixed, known call like this one, wiring the MCP Client node directly into the rest of the workflow, as above, is enough.

## Where the data protection guarantee holds

n8n never talks to `core_api_mock` (port `8000`) directly — it only ever reaches `mcp_server` (port `9000`), which is the only thing that calls `core_api_mock`. `config/settings.json` is still the single source of truth for what's exposed, exactly as with every other client.
