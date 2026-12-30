"""
Real HTTP tests against a genuinely running core_api_mock (not mocks) -
covers the gated-access rules: free key, subscriber key, no key, unknown
key, and that search never exposes body text.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_PORT = 8791  # deliberately not 8000, so this never collides with a dev server
BASE_URL = f"http://127.0.0.1:{TEST_PORT}"

FREE_ARTICLE_ID = "art-001"
SUBSCRIBER_ARTICLE_ID = "art-003"
SUBSCRIBER_KEY = "demo-subscriber-key-001"
BODY_ONLY_WORD = "scorching"  # only appears in art-016's body, nowhere else


def _port_open(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.2)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


@pytest.fixture(scope="module")
def core_api_server():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "src.core_api_mock.main:app",
            "--app-dir",
            str(PROJECT_ROOT),
            "--port",
            str(TEST_PORT),
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(50):
            if _port_open(TEST_PORT):
                break
            time.sleep(0.1)
        else:
            proc.kill()
            raise RuntimeError("core_api_mock did not start in time for tests")
        yield BASE_URL
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _get_article(base_url: str, article_id: str, api_key: str | None = None) -> httpx.Response:
    headers = {"X-API-Key": api_key} if api_key is not None else {}
    return httpx.get(f"{base_url}/api/v1/articles/{article_id}", headers=headers)


def test_free_article_full_content_with_no_key(core_api_server):
    resp = _get_article(core_api_server, FREE_ARTICLE_ID)
    assert resp.status_code == 200
    data = resp.json()
    assert "body" in data
    assert data["access"] == "free"
    assert data["caller_tier"] == "free"


def test_subscriber_article_with_no_key_is_restricted(core_api_server):
    resp = _get_article(core_api_server, SUBSCRIBER_ARTICLE_ID)
    assert resp.status_code == 200
    data = resp.json()
    assert "body" not in data
    assert data["message"] == "subscription required"
    assert data["caller_tier"] == "free"


def test_subscriber_article_with_subscriber_key_is_full(core_api_server):
    resp = _get_article(core_api_server, SUBSCRIBER_ARTICLE_ID, api_key=SUBSCRIBER_KEY)
    assert resp.status_code == 200
    data = resp.json()
    assert "body" in data
    assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in data["body"]
    assert data["caller_tier"] == "subscriber"


def test_subscriber_article_with_unknown_key_is_restricted(core_api_server):
    resp = _get_article(core_api_server, SUBSCRIBER_ARTICLE_ID, api_key="totally-made-up-key")
    assert resp.status_code == 200
    data = resp.json()
    assert "body" not in data
    assert data["message"] == "subscription required"
    assert data["caller_tier"] == "free"


def test_key_status_is_none_with_no_key(core_api_server):
    """key_status is purely informational - this asserts it alongside the
    existing caller_tier check, never in place of it."""
    resp = _get_article(core_api_server, FREE_ARTICLE_ID)
    data = resp.json()
    assert data["key_status"] == "none"
    assert data["caller_tier"] == "free"


def test_key_status_is_valid_with_free_key(core_api_server):
    resp = _get_article(core_api_server, FREE_ARTICLE_ID, api_key="demo-free-key-001")
    data = resp.json()
    assert data["key_status"] == "valid"
    assert data["caller_tier"] == "free"


def test_key_status_is_valid_with_subscriber_key(core_api_server):
    resp = _get_article(core_api_server, SUBSCRIBER_ARTICLE_ID, api_key=SUBSCRIBER_KEY)
    data = resp.json()
    assert data["key_status"] == "valid"
    assert data["caller_tier"] == "subscriber"


def test_key_status_is_unknown_with_unrecognized_key(core_api_server):
    resp = _get_article(core_api_server, SUBSCRIBER_ARTICLE_ID, api_key="totally-made-up-key")
    data = resp.json()
    assert data["key_status"] == "unknown"
    assert data["caller_tier"] == "free"


def test_search_response_has_no_key_status_field(core_api_server):
    """search_articles has no gating of its own (see its own docstring) -
    key_status is specific to get_article's per-caller response, not a
    general field added everywhere."""
    resp = httpx.get(f"{core_api_server}/api/v1/articles/search", params={"q": "bike"})
    for article in resp.json():
        assert "key_status" not in article


def test_key_status_never_leaks_the_actual_key_value(core_api_server):
    resp = _get_article(core_api_server, FREE_ARTICLE_ID, api_key="demo-free-key-001")
    data = resp.json()
    assert data["key_status"] in {"none", "unknown", "valid"}
    assert "demo-free-key-001" not in json.dumps(data)


def test_unknown_article_id_is_404(core_api_server):
    resp = _get_article(core_api_server, "does-not-exist")
    assert resp.status_code == 404


def test_search_matches_title_but_not_body_only_words(core_api_server):
    base_url = core_api_server
    hit = httpx.get(f"{base_url}/api/v1/articles/search", params={"q": "bike"})
    assert hit.status_code == 200
    assert any(a["id"] == "art-004" for a in hit.json())

    miss = httpx.get(f"{base_url}/api/v1/articles/search", params={"q": BODY_ONLY_WORD})
    assert miss.status_code == 200
    assert miss.json() == []


def test_search_results_never_include_body(core_api_server):
    resp = httpx.get(f"{core_api_server}/api/v1/articles/search")
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 30
    for article in results:
        assert "body" not in article
        assert "LEAK-MARKER" not in str(article)


def test_search_includes_subscriber_article_teasers_without_leaking(core_api_server):
    resp = httpx.get(f"{core_api_server}/api/v1/articles/search", params={"q": "chip design"})
    assert resp.status_code == 200
    results = resp.json()
    assert any(a["id"] == SUBSCRIBER_ARTICLE_ID and a["access"] == "subscriber" for a in results)
