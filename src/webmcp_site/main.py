"""
Minimal demo site for the WebMCP channel comparison (step 2 of
docs/research/webmcp_plan.md). Shows an article list and article detail
pages, with a no-password "login" that picks one of the two fixed demo
keys from config/demo_keys.json (read-only) - the same fake keys the MCP
channel's launcher uses. **This is a demo, not a real authentication
system** - stated on every page.

Design, per the approved plan:
- Reuses only build_url() from mcp_server/main.py (confirmed safe to
  import: no port opened, no background thread - see
  docs/research/webmcp_plan.md). Does NOT reuse call_endpoint() - the
  HTTP-forwarding code here (_fetch_json) is independently written, so
  the MCP-vs-WebMCP comparison isn't just two callers of the same
  function; it also returns parsed JSON for template rendering, not
  LLM-facing text.
- One shared httpx.AsyncClient for the whole process (FastAPI lifespan),
  exactly like mcp_server's app_lifespan - creating a new client per
  request was measured at ~314ms alone on this machine
  (experiments/results/e3b_client_creation.csv) and would make any
  channel comparison unfair.
- The session id is a random token (secrets.token_urlsafe). The API key
  never leaves the server: SESSIONS maps session id -> {tier, api_key} in
  process memory only; the browser gets only the session cookie
  (HttpOnly, SameSite=lax - not Secure, since this serves plain http://
  127.0.0.1, never https).
- A fresh session id is issued on every login; login also deletes the
  caller's previous session server-side (not just its cookie), so an old
  cookie replayed after a new login grants nothing. Logout deletes the
  session server-side too, not just the cookie.
- Article text is rendered through Jinja2's default auto-escaping
  (templates/*.html have no |safe anywhere) - inserted as text, never as
  raw HTML.
- Always binds 127.0.0.1 only - host is not configurable via environment
  variable on purpose, to remove any chance of an accidental 0.0.0.0
  bind. Port is WEBMCP_PORT (default 8080).

core_api_mock is never modified - this module only ever calls its
existing, unmodified endpoints.

Step 3 (tool registration) adds:
- config/settings.json is read read-only here too (same as mcp_server),
  but ONLY name/description/parameters ever reach the browser, via
  GET /api/tools - endpoint_url never leaves this process.
- src/webmcp_site/exposed_tools.json (its path overridable via
  WEBMCP_EXPOSED_TOOLS_PATH, so a test can point at a temporary copy
  without touching the committed file) lists which of settings.json's
  tool names may be published and called at all. A tool missing from
  this list is rejected by POST /api/tools/call even though it exists
  in settings.json - same as a name settings.json never defined.
- The one tool-call endpoint is POST-only and requires an Origin header
  that exactly matches this site's own origin (scheme+host+port); a
  foreign or missing Origin is rejected before anything else runs.
- The API key used for a call always comes from the caller's current
  session cookie, resolved fresh on every call (so logging out mid-page
  immediately drops the next call to free tier) - any "key"/"tier"/
  "api_key" field in a tool's input is rejected like any other field
  the tool's declared inputSchema does not define.
- All document.modelContext calls live in one file,
  static/webmcp_tools.js, which no-ops if the API is absent so the site
  still works as an ordinary page.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from mcp_server.main import build_url  # noqa: E402 - the one deliberate reuse, see module docstring

CORE_API_URL = "http://127.0.0.1:8000"
ARTICLE_URL_TEMPLATE = f"{CORE_API_URL}/api/v1/articles/{{id}}"
SEARCH_URL = f"{CORE_API_URL}/api/v1/articles/search"
DEMO_KEYS_PATH = PROJECT_ROOT / "config" / "demo_keys.json"
SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.json"
SESSION_COOKIE_NAME = "webmcp_session"

PORT = int(os.getenv("WEBMCP_PORT", "8080"))
EXPECTED_ORIGIN = f"http://127.0.0.1:{PORT}"

_demo_keys = json.loads(DEMO_KEYS_PATH.read_text(encoding="utf-8"))
TIER_KEYS = {"free": _demo_keys["free"], "subscriber": _demo_keys["subscriber"]}

# In-memory only - never written to disk, never sent to the browser.
# session_id -> {"tier": "free"|"subscriber", "api_key": <the real demo key>}
SESSIONS: dict[str, dict[str, str]] = {}

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def _input_schema_from_parameters(parameters: list[dict]) -> dict:
    """Builds a JSON Schema object for the browser from settings.json's
    parameter list - name/type/description/required only, independent of
    mcp_server's own schema-building (which goes through FastMCP/
    inspect.signature() instead)."""
    properties = {}
    required = []
    for p in parameters:
        properties[p["name"]] = {"type": p.get("type", "string"), "description": p.get("description", "")}
        if p.get("required", False):
            required.append(p["name"])
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _validate_tool_input(parameters: list[dict], raw_input: object) -> dict[str, object]:
    """Only fields the tool's own parameter list declares are accepted -
    this is also how a 'key'/'tier'/'api_key' field smuggled into a tool
    call's input is rejected: neither search_articles' nor get_article's
    declared parameters include any such field, so it is always
    'unexpected', regardless of its name. Raises ValueError (never lets a
    malformed call reach build_url or the Core API) with a message safe
    to show the caller."""
    if not isinstance(raw_input, dict):
        raise ValueError("input must be a JSON object")

    allowed_names = {p["name"] for p in parameters}
    unknown = sorted(set(raw_input) - allowed_names)
    if unknown:
        raise ValueError(f"unexpected input field(s): {unknown}")

    validated: dict[str, object] = {}
    for p in parameters:
        name = p["name"]
        if name in raw_input:
            value = raw_input[name]
            if p.get("type", "string") == "string" and not isinstance(value, str):
                raise ValueError(f"field {name!r} must be a string")
            validated[name] = value
        elif p.get("required", False):
            raise ValueError(f"missing required field {name!r}")
    return validated


_exposed_tools_path = Path(os.getenv("WEBMCP_EXPOSED_TOOLS_PATH", str(Path(__file__).resolve().parent / "exposed_tools.json")))
_exposed_tool_names = json.loads(_exposed_tools_path.read_text(encoding="utf-8"))
if not isinstance(_exposed_tool_names, list):
    raise ValueError(f"{_exposed_tools_path} must contain a JSON list of tool names")

_settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
_settings_tools_by_name = {t["name"]: t for t in _settings["tools"]}

# A name listed in exposed_tools.json but not defined in settings.json is
# simply dropped here - never published, never callable - exactly like a
# name settings.json never had.
_exposed_ordered = [name for name in _exposed_tool_names if name in _settings_tools_by_name]
ALLOWED_TOOL_NAMES: set[str] = set(_exposed_ordered)

TOOL_DEFS = {
    name: {
        "description": _settings_tools_by_name[name]["description"],
        "endpoint_url": _settings_tools_by_name[name]["endpoint_url"],
        "parameters": _settings_tools_by_name[name].get("parameters", []),
    }
    for name in _exposed_ordered
}

# Published to the browser via GET /api/tools: name, description, and a
# JSON-Schema input shape only. endpoint_url is deliberately absent from
# this structure, not just unused by the route that returns it.
PUBLIC_TOOLS = [
    {
        "name": name,
        "description": TOOL_DEFS[name]["description"],
        "inputSchema": _input_schema_from_parameters(TOOL_DEFS[name]["parameters"]),
    }
    for name in _exposed_ordered
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient() as client:
        app.state.http_client = client
        yield


app = FastAPI(title="WebMCP demo site", lifespan=lifespan)
app.mount(
    "/static",
    StaticFiles(directory=str(Path(__file__).resolve().parent / "static")),
    name="static",
)


def _session_for(request: Request) -> dict[str, str] | None:
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id is None:
        return None
    return SESSIONS.get(session_id)  # None for an unknown/fake session id - same as "not logged in"


async def _fetch_json(url: str, api_key: str | None, client: httpx.AsyncClient) -> dict | list:
    """Independent forwarding implementation (not mcp_server's
    call_endpoint) - returns parsed JSON for template rendering instead of
    LLM-facing text. A non-2xx response raises httpx.HTTPStatusError;
    callers decide how to handle it (see article_detail's 404 case)."""
    headers = {"X-API-Key": api_key} if api_key else {}
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.json()


@app.get("/")
async def article_list(request: Request):
    client: httpx.AsyncClient = app.state.http_client
    articles = await _fetch_json(SEARCH_URL, None, client)
    session = _session_for(request)
    return templates.TemplateResponse(
        request, "article_list.html",
        {"articles": articles, "session": session},
    )


# The closed (subscriber-only) article used throughout this project's
# manual client runs (docs/research/manual_runs/) - kept as the demo
# page's default selection for consistency with those evidence files.
DEFAULT_DEMO_ARTICLE_ID = "art-004"


@app.get("/demo")
async def webmcp_demo(request: Request):
    """Live WebMCP demo page - shows the current login, the tools
    registered via document.modelContext on this page, an article
    picker, and a button that calls get_article through
    executeTool() exactly as a browser-based agent would. No AI model
    is involved - see the on-page disclaimer. All document.modelContext
    use lives in static/webmcp_tools.js; this route only renders the
    article list server-side and lets the page's own small script
    (in demo.html, not touching modelContext itself) drive the UI
    through webmcp_tools.js's exposed window.webmcpDemo API."""
    client: httpx.AsyncClient = app.state.http_client
    articles = await _fetch_json(SEARCH_URL, None, client)
    session = _session_for(request)
    return templates.TemplateResponse(
        request, "demo.html",
        {"articles": articles, "session": session, "default_article_id": DEFAULT_DEMO_ARTICLE_ID},
    )


@app.get("/articles/{article_id}")
async def article_detail(article_id: str, request: Request):
    client: httpx.AsyncClient = app.state.http_client
    session = _session_for(request)
    api_key = session["api_key"] if session else None

    try:
        url = build_url(ARTICLE_URL_TEMPLATE, {"id": article_id})
    except ValueError as e:
        return templates.TemplateResponse(
            request, "error.html", {"message": f"Invalid input: {e}", "session": session}, status_code=400,
        )

    try:
        article = await _fetch_json(url, api_key, client)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return templates.TemplateResponse(
                request, "error.html",
                {"message": f"No article with id {article_id!r}", "session": session},
                status_code=404,
            )
        raise

    return templates.TemplateResponse(
        request, "article_detail.html", {"article": article, "session": session},
    )


@app.post("/login")
async def login(request: Request, tier: str = Form(...)):
    if tier not in TIER_KEYS:
        return RedirectResponse("/", status_code=303)

    old_session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if old_session_id is not None:
        SESSIONS.pop(old_session_id, None)  # a new login retires the old session, not just its cookie

    session_id = secrets.token_urlsafe(32)  # fresh id every login, never reused
    SESSIONS[session_id] = {"tier": tier, "api_key": TIER_KEYS[tier]}

    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="lax",
        secure=False,  # this site is plain http://127.0.0.1, never https
    )
    return response


@app.post("/logout")
async def logout(request: Request):
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id is not None:
        SESSIONS.pop(session_id, None)  # remove server-side, not just the cookie
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response


@app.get("/api/tools")
async def list_tools():
    """Read-only, no session involved - the published shape (name,
    description, inputSchema) carries nothing session-specific or
    internal, so this is safe to serve regardless of Origin."""
    return PUBLIC_TOOLS


@app.post("/api/tools/call")
async def call_tool(request: Request):
    origin = request.headers.get("origin")
    if origin is None or origin != EXPECTED_ORIGIN:
        return JSONResponse({"error": "rejected: missing or foreign Origin"}, status_code=403)

    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    if not isinstance(body, dict) or "name" not in body:
        return JSONResponse({"error": "body must be an object with a 'name' field"}, status_code=400)

    tool_name = body.get("name")
    if not isinstance(tool_name, str):
        # Caught before the set-membership check below: an unhashable
        # "name" (a list, a dict, ...) would otherwise raise TypeError
        # there and surface as a 500, not a clear 400.
        return JSONResponse({"error": "'name' must be a string"}, status_code=400)
    if tool_name not in ALLOWED_TOOL_NAMES:
        # Covers both a name settings.json never defined and one that
        # exists there but is missing from exposed_tools.json - same
        # rejection either way.
        return JSONResponse({"error": f"tool {tool_name!r} is not exposed"}, status_code=403)

    tool_def = TOOL_DEFS[tool_name]
    try:
        validated_input = _validate_tool_input(tool_def["parameters"], body.get("input", {}))
    except ValueError as e:
        return JSONResponse({"error": f"invalid input: {e}"}, status_code=400)

    # Resolved fresh for this call - if the page has since logged out,
    # this is already None, regardless of what the page's JS last knew.
    session = _session_for(request)
    api_key = session["api_key"] if session else None

    try:
        url = build_url(tool_def["endpoint_url"], validated_input)
    except ValueError as e:
        return JSONResponse({"error": f"invalid input: {e}"}, status_code=400)

    client: httpx.AsyncClient = app.state.http_client
    try:
        result = await _fetch_json(url, api_key, client)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except ValueError:
            detail = str(e)
        return JSONResponse({"error": detail}, status_code=e.response.status_code)
    except httpx.HTTPError as e:
        return JSONResponse({"error": f"error contacting Core API: {type(e).__name__}"}, status_code=502)

    return JSONResponse({"result": result})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT)
