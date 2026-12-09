# Client Setup: LibreChat

**Not yet live-verified** — script written and compiled, but not yet run end-to-end. Update this note once tested.

## What makes this different from every other client

LibreChat isn't a personal app or CLI — it's a **self-hosted, multi-user web app** (an open-source, private ChatGPT-style chat interface) that an admin deploys once, typically via Docker, and many separate users then log into and share. That's a different shape from every other client so far: the MCP connection and the LLM provider are both configured **once, centrally**, not per user.

**What you need**: a Gemini API key — the same free key already used for Gemini CLI, Goose, LlamaIndex, and LangChain in this project. Important difference from those: this key gets written into a shared config file that **every user of this LibreChat instance will use** — don't reuse a key you don't want shared with everyone who gets access to it.

## 1. Start the server side (two terminals)

**Terminal 1 — mock backend:**
```
venv\Scripts\activate
uvicorn src.core_api_mock.main:app --reload
```

**Terminal 2 — MCP server, HTTP mode:**
```powershell
venv\Scripts\activate
$env:MCP_TRANSPORT = "streamable-http"
venv\Scripts\python.exe src\mcp_server\main.py
```
Confirm it logs `Uvicorn running on http://127.0.0.1:9000`. Both terminals must stay open.

## 2. Prerequisites

- **Git** and **Docker** (with Docker Compose) installed.
- LibreChat runs inside a container, so it reaches our MCP server via `host.docker.internal:9000`, not `127.0.0.1:9000` — `127.0.0.1` from inside a container means the container itself, not this machine. The script and the manual steps below both account for this.

## 3. Run the script

```
venv\Scripts\python.exe scripts\setup_librechat.py
```
Paste your Gemini API key when asked (hidden input — **only into this terminal prompt, never elsewhere**).

What it does:
1. Clones LibreChat (if not already present) to `~/LibreChat`.
2. Copies `.env.example` to `.env` (only if `.env` doesn't already exist, so a previous customized one is never overwritten).
3. Sets `GOOGLE_KEY` to your real API key (not LibreChat's `user_provided` sentinel, which would instead ask every individual user for their own key), adds `google` to `ENDPOINTS` if missing, and sets `GOOGLE_MODELS`.
4. Writes `librechat.yaml` with our MCP server registered under `mcpServers`, using `host.docker.internal` for the URL.
5. Runs `docker compose up -d` — first run pulls several images (the app, MongoDB, etc.) and can take a few minutes; later runs are fast.

**One manual step the script can't skip**: open `http://localhost:3080` and register an account — LibreChat requires a login even for a self-hosted instance. Then pick the **Google** endpoint and ask something that should use a tool, e.g. "Check if the core API is healthy."

## How it works — manual path (what the script automates)

An admin edits `librechat.yaml`, adding an entry under `mcpServers` with `type: streamable-http` and `url`, then restarts LibreChat (servers initialize at startup). After that, every logged-in user's conversation can trigger the tool.

LibreChat's backend sends JSON-RPC 2.0 requests over HTTP POST to the server on users' behalf — an `initialize` call once at LibreChat startup, a `tools/list` call to register the tool schemas, and a `tools/call` request whenever any user's conversation triggers one. Same protocol as every other client, but issued from one shared backend instead of each user's own machine.

## Verify

Once containers are up and you're logged in:
1. Select the **Google** endpoint/model in the chat UI.
2. Start a new chat, and look for a dropdown/picker **below the message input box** — this is where configured MCP servers show up for regular (non-Agent) chat. Select `internal-system-bridge` there. This step is required every time: the server being configured centrally doesn't mean it's automatically attached to a conversation — each user has to pick it for that chat, or the model has no tools available and will just say it can't check anything.
3. Ask: "Check if the core API is healthy."
4. A successful reply using real data from `core_api_mock` confirms the connection works — and any other account created on this same instance should be able to do the same, without any per-user setup (aside from picking the server in the chat picker).

## Who this is actually for

Unlike Goose/Gemini CLI (personal, single-user tools), LibreChat is for **IT/platform teams offering a shared internal AI chat portal** to a whole team or company — one deployment, one configuration, many users who never touch an API key or a config file themselves.
