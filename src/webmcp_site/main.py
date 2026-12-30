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
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from mcp_server.main import build_url  # noqa: E402 - the one deliberate reuse, see module docstring

CORE_API_URL = "http://127.0.0.1:8000"
ARTICLE_URL_TEMPLATE = f"{CORE_API_URL}/api/v1/articles/{{id}}"
SEARCH_URL = f"{CORE_API_URL}/api/v1/articles/search"
DEMO_KEYS_PATH = PROJECT_ROOT / "config" / "demo_keys.json"
SESSION_COOKIE_NAME = "webmcp_session"

_demo_keys = json.loads(DEMO_KEYS_PATH.read_text(encoding="utf-8"))
TIER_KEYS = {"free": _demo_keys["free"], "subscriber": _demo_keys["subscriber"]}

# In-memory only - never written to disk, never sent to the browser.
# session_id -> {"tier": "free"|"subscriber", "api_key": <the real demo key>}
SESSIONS: dict[str, dict[str, str]] = {}

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient() as client:
        app.state.http_client = client
        yield


app = FastAPI(title="WebMCP demo site", lifespan=lifespan)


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


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("WEBMCP_PORT", "8080"))
    uvicorn.run(app, host="127.0.0.1", port=port)
