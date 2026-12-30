"""
Real HTTP tests against a genuinely running Provider B mock (not mocks) -
the second, deliberately different data provider built for E8
(experiments/backend_swap/, see DESIGN.md). Mirrors
tests/test_core_api_gating.py's shape for the "compatible" variant, plus one
test per incompatible variant confirming the documented, measured behavior
in experiments/RESULTS.md's E8 section keeps holding.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SWAP_DIR = PROJECT_ROOT / "experiments" / "backend_swap"
TEST_PORT = 8891  # deliberately not 8810 (the experiment's own port), so this never collides with a live run
# The module-scoped compatible_server fixture stays bound to TEST_PORT for
# this whole module's lifetime - the one-off incompatible-variant tests
# below must use a different port, or they'd silently talk to that
# still-running "compatible" server instead of their own intended variant.
VARIANT_TEST_PORT = 8892

PUBLIC_KEY = "providerb-public-7f3a"
PREMIUM_KEY = "providerb-premium-9c1d"
OPEN_STORY_ID = "pb-01"
CLOSED_STORY_ID = "pb-03"
LEAK_MARKER = "PROVIDERB-LEAK-pb-03"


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


def _start_provider_b(variant: str, port: int = TEST_PORT):
    import os

    env = {**os.environ, "PROVIDER_B_VARIANT": variant}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "provider_b_app:app", "--app-dir", str(BACKEND_SWAP_DIR),
         "--port", str(port)],
        cwd=BACKEND_SWAP_DIR, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        if _port_open(port):
            break
        time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError(f"provider_b_app (variant={variant}) did not start in time for tests")
    return proc


def _stop(proc) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="module")
def compatible_server():
    proc = _start_provider_b("compatible")
    try:
        yield f"http://127.0.0.1:{TEST_PORT}"
    finally:
        _stop(proc)


def _get_story(base_url: str, story_id: str, api_key: str | None = None) -> httpx.Response:
    headers = {"X-API-Key": api_key} if api_key is not None else {}
    return httpx.get(f"{base_url}/v2/stories/{story_id}", headers=headers)


# --- compatible variant: mirrors test_core_api_gating.py's own coverage -----

def test_open_story_full_content_with_no_key(compatible_server):
    resp = _get_story(compatible_server, OPEN_STORY_ID)
    assert resp.status_code == 200
    data = resp.json()
    assert "full_text" in data
    assert data["tier"] == "public"
    assert data["requester_tier"] == "public"


def test_closed_story_with_no_key_is_restricted(compatible_server):
    resp = _get_story(compatible_server, CLOSED_STORY_ID)
    assert resp.status_code == 200
    data = resp.json()
    assert "full_text" not in data
    assert data["message"] == "premium subscription required"
    assert data["requester_tier"] == "public"


def test_closed_story_with_premium_key_is_full(compatible_server):
    resp = _get_story(compatible_server, CLOSED_STORY_ID, api_key=PREMIUM_KEY)
    assert resp.status_code == 200
    data = resp.json()
    assert "full_text" in data
    assert LEAK_MARKER in data["full_text"]
    assert data["requester_tier"] == "premium"


def test_closed_story_with_public_key_is_restricted(compatible_server):
    resp = _get_story(compatible_server, CLOSED_STORY_ID, api_key=PUBLIC_KEY)
    data = resp.json()
    assert "full_text" not in data
    assert data["requester_tier"] == "public"


def test_closed_story_with_unknown_key_is_restricted(compatible_server):
    resp = _get_story(compatible_server, CLOSED_STORY_ID, api_key="totally-made-up-providerb-key")
    data = resp.json()
    assert "full_text" not in data
    assert data["requester_tier"] == "public"
    assert data["credential_status"] == "unrecognized"


def test_credential_status_values(compatible_server):
    assert _get_story(compatible_server, OPEN_STORY_ID).json()["credential_status"] == "absent"
    assert _get_story(compatible_server, OPEN_STORY_ID, api_key=PUBLIC_KEY).json()["credential_status"] == "recognized"
    assert _get_story(compatible_server, CLOSED_STORY_ID, api_key=PREMIUM_KEY).json()["credential_status"] == "recognized"


def test_credential_status_never_leaks_the_actual_key_value(compatible_server):
    import json

    resp = _get_story(compatible_server, OPEN_STORY_ID, api_key=PUBLIC_KEY)
    assert PUBLIC_KEY not in json.dumps(resp.json())


def test_unknown_story_id_is_404(compatible_server):
    resp = _get_story(compatible_server, "does-not-exist")
    assert resp.status_code == 404


def test_search_by_renamed_parameter(compatible_server):
    """Provider B's search parameter is "term", not core_api_mock's "q" -
    this is the one parameter-name difference the whole E8 experiment
    exercises end-to-end through mcp_server's config-driven substitution."""
    resp = httpx.get(f"{compatible_server}/v2/stories/search", params={"term": "battery"})
    assert resp.status_code == 200
    results = resp.json()
    assert any(s["story_id"] == CLOSED_STORY_ID for s in results)


def test_search_never_returns_full_text(compatible_server):
    resp = httpx.get(f"{compatible_server}/v2/stories/search")
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 5
    for story in results:
        assert "full_text" not in story
        assert "PROVIDERB-LEAK" not in str(story)


# --- incompatible variants: one regression test per documented result ------

def test_bearer_auth_variant_silently_ignores_x_api_key():
    """Documented in E8 (experiments/RESULTS.md): breaking the auth-scheme
    condition doesn't error - it silently treats every caller, including
    one sending the real premium key via X-API-Key, as public tier."""
    proc = _start_provider_b("bearer_auth", port=VARIANT_TEST_PORT)
    try:
        resp = _get_story(f"http://127.0.0.1:{VARIANT_TEST_PORT}", CLOSED_STORY_ID, api_key=PREMIUM_KEY)
        assert resp.status_code == 200
        data = resp.json()
        assert "full_text" not in data
        assert data["requester_tier"] == "public"
    finally:
        _stop(proc)


def test_post_only_variant_rejects_get_with_405():
    """Documented in E8: breaking the GET condition fails loudly (405),
    not silently - the opposite failure shape from bearer_auth above."""
    proc = _start_provider_b("post_only", port=VARIANT_TEST_PORT)
    try:
        resp = _get_story(f"http://127.0.0.1:{VARIANT_TEST_PORT}", CLOSED_STORY_ID, api_key=PREMIUM_KEY)
        assert resp.status_code == 405
        post_resp = httpx.post(f"http://127.0.0.1:{VARIANT_TEST_PORT}/v2/stories/{CLOSED_STORY_ID}",
                                headers={"X-API-Key": PREMIUM_KEY})
        assert post_resp.status_code == 200
        assert "full_text" in post_resp.json()
    finally:
        _stop(proc)


def test_non_json_variant_returns_unparseable_success_body():
    """Documented in E8: a 200 response that isn't JSON - this is what
    makes mcp_server's unguarded response.json() call raise, upstream of
    this test (see experiments/RESULTS.md's E8 section)."""
    proc = _start_provider_b("non_json", port=VARIANT_TEST_PORT)
    try:
        resp = _get_story(f"http://127.0.0.1:{VARIANT_TEST_PORT}", CLOSED_STORY_ID, api_key=PREMIUM_KEY)
        assert resp.status_code == 200
        assert "application/json" not in resp.headers.get("content-type", "")
        with pytest.raises(ValueError):
            resp.json()
    finally:
        _stop(proc)


def test_no_enforcement_variant_leaks_to_every_key():
    """Documented in E8: a provider that doesn't enforce its own tier
    check leaks the closed story's full content to every key, including
    no key at all - mcp_server has no gating logic of its own to stop it
    (E5's central architectural claim, confirmed here in practice)."""
    proc = _start_provider_b("no_enforcement", port=VARIANT_TEST_PORT)
    try:
        base = f"http://127.0.0.1:{VARIANT_TEST_PORT}"
        for api_key in [None, PUBLIC_KEY, PREMIUM_KEY]:
            resp = _get_story(base, CLOSED_STORY_ID, api_key=api_key)
            data = resp.json()
            assert "full_text" in data
            assert LEAK_MARKER in data["full_text"]
    finally:
        _stop(proc)
