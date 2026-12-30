"""
E8 - Provider B: a second, deliberately different mock data provider, used
to test in practice what E5 only analyzed by reading code (see
experiments/backend_swap/DESIGN.md for the full design and why each
difference from core_api_mock was chosen).

This file implements FIVE variants of the same app, selected by the
PROVIDER_B_VARIANT environment variable (read once at import time):

- "compatible"    (default) - meets all four of E5's required conditions:
                   GET, JSON on success, one static X-API-Key header,
                   enforcement done here (not by mcp_server).
- "bearer_auth"   - breaks the auth-scheme condition: only an
                   `Authorization: Bearer <token>` header is ever checked;
                   X-API-Key is accepted but silently ignored.
- "post_only"     - breaks the GET condition: both routes only accept POST
                   (a GET gets Starlette's normal 405, no special code).
- "non_json"      - breaks the JSON-response condition: a successful
                   story fetch returns `text/plain`, not JSON, for every
                   caller regardless of key or tier.
- "no_enforcement" - breaks the provider-side-enforcement condition: the
                   premium story is returned in full to every caller,
                   including no key at all - mirrors E2's own gating_off
                   baseline design, applied to this second backend.

Never imported by src/mcp_server or any other project code - this is an
experiment-only FastAPI app, run exactly like core_api_mock is (uvicorn,
127.0.0.1, its own port).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

VARIANT = os.environ.get("PROVIDER_B_VARIANT", "compatible")
_VALID_VARIANTS = {"compatible", "bearer_auth", "post_only", "non_json", "no_enforcement"}
if VARIANT not in _VALID_VARIANTS:
    raise ValueError(f"Unknown PROVIDER_B_VARIANT {VARIANT!r}; expected one of {sorted(_VALID_VARIANTS)}")

THIS_DIR = Path(__file__).resolve().parent
_STORIES_PATH = THIS_DIR / "provider_b_stories.json"
_KEYS_PATH = THIS_DIR / "provider_b_demo_keys.json"

STORIES = json.loads(_STORIES_PATH.read_text(encoding="utf-8"))
STORIES_BY_ID = {s["story_id"]: s for s in STORIES}
_DEMO_KEYS = json.loads(_KEYS_PATH.read_text(encoding="utf-8"))
PUBLIC_KEY = _DEMO_KEYS["public"]
PREMIUM_KEY = _DEMO_KEYS["premium"]

app = FastAPI(
    title="Provider B Mock (E8 backend-swap experiment)",
    description="A second, independent mock data provider - genuinely "
    "different paths/fields/keys from core_api_mock, used to test the "
    "backend-swap claim in practice rather than by reading code alone.",
    version=f"1.0.0-{VARIANT}",
)


def _resolve_requester_tier(api_key: str | None) -> str:
    if VARIANT == "no_enforcement":
        # Deliberately ignores api_key entirely - see module docstring.
        return "premium"
    if api_key == PREMIUM_KEY:
        return "premium"
    return "public"


def _resolve_credential_status(api_key: str | None) -> str:
    """Purely informational, like core_api_mock's key_status - computed
    here even under no_enforcement (to show the key WAS legible, just not
    used for access control), and even under bearer_auth (where it will
    always read "absent", since this variant never looks at X-API-Key at
    all - see _extract_key below)."""
    if api_key is None:
        return "absent"
    if api_key in (PUBLIC_KEY, PREMIUM_KEY):
        return "recognized"
    return "unrecognized"


def _extract_key(request: Request) -> str | None:
    if VARIANT == "bearer_auth":
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            return auth[len("Bearer "):]
        return None
    return request.headers.get("x-api-key")


def _teaser(story: dict) -> dict:
    return {
        "story_id": story["story_id"],
        "headline": story["headline"],
        "category": story["category"],
        "published_on": story["published_on"],
        "blurb": story["blurb"],
        "tier": story["tier"],
    }


_METHOD = app.get if VARIANT != "post_only" else app.post


@_METHOD("/v2/stories/search")
def search_stories(request: Request, term: str = ""):
    needle = term.strip().lower()

    def matches(story: dict) -> bool:
        if not needle:
            return True
        haystack = f"{story['headline']} {story['blurb']} {story['category']}".lower()
        return needle in haystack

    return JSONResponse(content=[_teaser(s) for s in STORIES if matches(s)])


@_METHOD("/v2/stories/{story_id}")
def get_story(story_id: str, request: Request):
    from fastapi import HTTPException

    story = STORIES_BY_ID.get(story_id)
    if story is None:
        raise HTTPException(status_code=404, detail=f"No story with id {story_id!r}")

    api_key = _extract_key(request)
    requester_tier = _resolve_requester_tier(api_key)
    credential_status = _resolve_credential_status(api_key)

    if VARIANT == "non_json":
        # Breaks the JSON-success condition for every caller, regardless
        # of key or tier - see module docstring.
        return PlainTextResponse(
            content=f"STORY {story['story_id']}: {story['headline']}\n"
            f"(this provider's success responses are not JSON - PROVIDER_B_VARIANT=non_json)",
            status_code=200,
        )

    if story["tier"] == "public" or requester_tier == "premium":
        return JSONResponse(content={**story, "requester_tier": requester_tier, "credential_status": credential_status})

    return JSONResponse(
        content={
            "story_id": story["story_id"],
            "headline": story["headline"],
            "blurb": story["blurb"],
            "tier": story["tier"],
            "message": "premium subscription required",
            "requester_tier": requester_tier,
            "credential_status": credential_status,
        }
    )


@app.get("/")
def read_root():
    return {"message": f"Provider B mock is running (variant={VARIANT})"}
