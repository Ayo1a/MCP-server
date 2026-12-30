# Client Setup: LibreChat

**Not yet live-verified** — script written and compiled, but not yet run end-to-end. Update this note once tested.

## What makes this different from every other client

LibreChat isn't a personal app or CLI — it's a **self-hosted, multi-user web app** (an open-source, private ChatGPT-style chat interface) that an admin deploys once, typically via Docker, and many separate users then log into and share. That's a different shape from every other client so far: the MCP connection and the LLM provider are both configured **once, centrally**, not per user.

**What you need**: a Gemini API key — the same free key already used for Gemini CLI, Goose, LlamaIndex, and LangChain in this project. Important difference from those: this key is **shared by every user of this LibreChat instance** — don't reuse a key you don't want shared with everyone who gets access to it. Unlike the other clients, the key is never written into a plaintext file here: it's resolved from the OS keychain (or prompted once and then remembered there) and injected straight into the running container's environment at `docker compose up` time.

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

- **Git** and **Docker** (with Docker Compose) installed and **running** — the launcher checks this first (`docker info` + `docker compose version`) and refuses to continue with a clear message if either fails, rather than clone/write anything and fail later.
- LibreChat runs inside a container, so it reaches our MCP server via `host.docker.internal:9000`, not `127.0.0.1:9000` — `127.0.0.1` from inside a container means the container itself, not this machine. On native Linux Docker (not Docker Desktop), `host.docker.internal` doesn't resolve on its own, so the launcher adds an `extra_hosts: host.docker.internal:host-gateway` entry for the `api` service in that case.

## 3. Run the launcher

```
venv\Scripts\python.exe -m mcp_sdk.launcher
```
Pick **LibreChat** from the menu. Paste your Gemini API key when asked (hidden input — **only into this terminal prompt, never elsewhere**; skipped entirely if it's already in your OS keychain from a previous run).

Add `--dry-run` to preview exactly what would be cloned/written/started without touching anything — useful for checking the plan before a first run on a new machine.

What it does (`src/mcp_sdk/launcher/wire_librechat.py`):
1. Pre-flight: confirms Docker is installed and running; exits immediately with an actionable message if not.
2. Resolves the Gemini key via `mcp_sdk.auth` — environment variable, then OS keychain, then a hidden prompt (which also saves it to the keychain for next time).
3. Clones LibreChat (if not already present) to `~/LibreChat`.
4. Copies `.env.example` to `.env` (only if `.env` doesn't already exist, so a previous customized one is never overwritten), adds `google` to `ENDPOINTS` if missing, and sets `GOOGLE_MODELS`. It deliberately does **not** write `GOOGLE_KEY` into this file.
5. Writes `librechat.yaml` with our MCP server registered under `mcpServers`, using `host.docker.internal` for the URL.
6. Writes `docker-compose.override.yml` to mount `librechat.yaml` into the `api` service and to inject `GOOGLE_KEY=${GOOGLE_KEY}` into that service's `environment:` — a placeholder only; Compose substitutes it from whatever process runs `docker compose`, so the real key is never written to a file. All of these edits are idempotent: re-running the launcher on an already-configured instance just confirms everything's already in place.
7. Runs `docker compose up -d` with `GOOGLE_KEY` set on that one subprocess's environment — first run pulls several images (the app, MongoDB, etc.) and can take a few minutes; later runs are fast.

**One manual step the launcher can't skip**: open `http://localhost:3080` and register an account — LibreChat requires a login even for a self-hosted instance. Then pick the **Google** endpoint and ask something that should use a tool, e.g. "Check if the core API is healthy."

### Running `docker compose` manually

If you ever run `docker compose up` yourself from `~/LibreChat`, outside the launcher, `GOOGLE_KEY` won't be set — it only ever lives in the launcher subprocess's environment and your OS keychain, never in a file Compose reads automatically. You'll need to provide it yourself:
```powershell
$env:GOOGLE_KEY = "<your key>"; docker compose up -d
```
```bash
GOOGLE_KEY="<your key>" docker compose up -d
```
Without it, the `api` container starts fine but the Google endpoint has no working key.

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
