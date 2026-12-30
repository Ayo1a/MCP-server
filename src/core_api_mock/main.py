import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI(
    title="Core API Mock Server",
    description="Simulates internal company backend systems for MCP infrastructure development",
    version="1.0.0"
)

# Gated-access demo data. __file__ is src/core_api_mock/main.py, so these are
# siblings/project-root-relative paths, not dependent on the process cwd.
_ARTICLES_PATH = Path(__file__).resolve().parent / "articles.json"
_DEMO_KEYS_PATH = Path(__file__).resolve().parents[2] / "config" / "demo_keys.json"

ARTICLES = json.loads(_ARTICLES_PATH.read_text(encoding="utf-8"))
ARTICLES_BY_ID = {a["id"]: a for a in ARTICLES}
_DEMO_KEYS = json.loads(_DEMO_KEYS_PATH.read_text(encoding="utf-8"))
FREE_KEY = _DEMO_KEYS["free"]
SUBSCRIBER_KEY = _DEMO_KEYS["subscriber"]


def _resolve_tier(api_key: str | None) -> str:
    """Missing or unknown key -> "free". Only an exact match on the demo
    subscriber key resolves to "subscriber" - this is the one and only
    gating check in the whole demo, deliberately kept in one place."""
    if api_key == SUBSCRIBER_KEY:
        return "subscriber"
    return "free"


def _resolve_key_status(api_key: str | None) -> str:
    """Purely informational, never a gating input - access is decided only
    by _resolve_tier() above, and this never changes that. A wrong or
    missing key currently looks identical to the free tier from the
    response alone (found during manual testing: a Claude Desktop key that
    hadn't actually taken effect was indistinguishable from no key at all,
    see docs/research/findings.md #9e) - this field exists purely so a
    caller can tell those apart without it affecting what they're allowed
    to see. "none" (no X-API-Key header/env var sent at all), "unknown" (a
    key was sent but matches neither demo key), or "valid" (matches the
    free or the subscriber demo key, whichever tier that key happens to
    grant). The key itself is never echoed back - only this classification."""
    if api_key is None:
        return "none"
    if api_key == FREE_KEY or api_key == SUBSCRIBER_KEY:
        return "valid"
    return "unknown"

# דאטה מדומה עבור כלי הטקסט
MOCK_TEXT_DATA = {
    "report_id": "REP-2026-XYZ",
    "status": "Success",
    "generated_at": "2026-06-17T12:00:00Z",
    "content": "### Internal System Status Report\n\nAll core components are operating within normal parameters.\n- **Database:** Stable (99.9% uptime)\n- **Authentication Gateway:** Nominal latency (45ms)\n- **Storage Clusters:** 62% capacity utilized."
}

# דאטה מדומה עבור כלי התמונה
MOCK_IMAGE_DATA = {
    "image_id": "IMG-404-DATA",
    "format": "PNG",
    "dimensions": "1024x1024",
    "mock_url": "https://placeholder.pics/svg/300",
    "status": "Rendered"
}

@app.get("/")
def read_root():
    return {"message": "Internal Core API Mock is running successfully!"}

@app.get("/api/v1/data/text")
def get_mock_text():
    """Returns static, well-formed markdown data mimicking internal database logs."""
    return JSONResponse(content=MOCK_TEXT_DATA)

@app.get("/api/v1/data/image")
def get_mock_image():
    """Returns simulated image metadata mimicking media generation pipelines."""
    return JSONResponse(content=MOCK_IMAGE_DATA)


@app.get("/api/v1/articles/search")
def search_articles(q: str = ""):
    """Returns teaser info for every matching article, regardless of the
    caller's key - access gating only applies to fetching one article's
    full body (see get_article below). Matches title, summary, and section
    only; body is never searched or returned here, so a search can't be
    used to see the content of a closed (subscriber) article."""
    needle = q.strip().lower()

    def matches(article: dict) -> bool:
        if not needle:
            return True
        haystack = f"{article['title']} {article['summary']} {article['section']}".lower()
        return needle in haystack

    return JSONResponse(
        content=[
            {
                "id": a["id"],
                "title": a["title"],
                "section": a["section"],
                "date": a["date"],
                "summary": a["summary"],
                "access": a["access"],
            }
            for a in ARTICLES
            if matches(a)
        ]
    )


@app.get("/api/v1/articles/{article_id}")
def get_article(article_id: str, request: Request):
    """Free article -> full record to anyone. Subscriber article -> full
    record only with the demo subscriber key; everyone else gets title,
    summary, and a "subscription required" message - body is never read
    into the response at all in that case, so there's nothing to leak.
    `caller_tier` is always included so a caller can see which tier their
    key (or lack of one) was resolved to. `key_status` is also always
    included (see _resolve_key_status) - purely informational, it never
    changes `caller_tier` or what's returned, only whether a key was sent
    at all and whether it was recognized."""
    article = ARTICLES_BY_ID.get(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail=f"No article with id {article_id!r}")

    api_key = request.headers.get("x-api-key")
    tier = _resolve_tier(api_key)
    key_status = _resolve_key_status(api_key)

    if article["access"] == "free" or tier == "subscriber":
        return JSONResponse(content={**article, "caller_tier": tier, "key_status": key_status})

    return JSONResponse(
        content={
            "id": article["id"],
            "title": article["title"],
            "summary": article["summary"],
            "access": article["access"],
            "message": "subscription required",
            "caller_tier": tier,
            "key_status": key_status,
        }
    )