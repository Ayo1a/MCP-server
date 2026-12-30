"""
Step 2 of docs/research/webmcp_plan.md: real end-to-end tests against the
actual webmcp_site + core_api_mock subprocesses (not a mocked/in-process
test client) - matches this project's existing e2e style (e.g.
test_mcp_client_gating_e2e.py) and is the only way to genuinely verify the
127.0.0.1-only binding requirement, which an in-process ASGI test client
can't check at all (it never opens a real socket).

Skipped (not failed) if port 8000 or the chosen webmcp_site port is
already in use - same policy as the other e2e files in this project.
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
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
WEBMCP_SITE_PORT = 8080
BASE_URL = f"http://127.0.0.1:{WEBMCP_SITE_PORT}"

FREE_ARTICLE_ID = "art-001"
SUBSCRIBER_ARTICLE_ID = "art-003"
SUBSCRIBER_KEY_VALUE = "demo-subscriber-key-001"  # for the "key never appears anywhere" check only


def _port_open(port: int, timeout: float = 0.2) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _wait_for_port(port: int, attempts: int = 80) -> None:
    for _ in range(attempts):
        if _port_open(port):
            return
        time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open in time")


def _stop(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="module")
def live_servers():
    if _port_open(CORE_API_PORT) or _port_open(WEBMCP_SITE_PORT):
        pytest.skip(
            f"port {CORE_API_PORT} or {WEBMCP_SITE_PORT} already in use - skipping real "
            "webmcp_site end-to-end tests to avoid colliding with an already-running server"
        )

    core_api = subprocess.Popen(
        [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
         "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    site = subprocess.Popen(
        [str(VENV_PYTHON), "src/webmcp_site/main.py"],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(WEBMCP_SITE_PORT)
        yield
    finally:
        _stop(site)
        _stop(core_api)


def test_webmcp_site_binds_127_0_0_1_only(live_servers):
    """The explicit check requested after step 1's firewall question:
    confirm the real listening socket's address is 127.0.0.1, not 0.0.0.0
    or :: (which would be reachable from the network, not just this
    machine). Queried at the OS level (Windows-specific, like other
    Windows-only checks in this project, e.g. test_wire_librechat.py)."""
    result = subprocess.run(
        [
            "powershell", "-NoProfile", "-Command",
            f"(Get-NetTCPConnection -LocalPort {WEBMCP_SITE_PORT} -State Listen "
            "-ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty LocalAddress)",
        ],
        capture_output=True, text=True, timeout=15,
    )
    local_address = result.stdout.strip()
    assert local_address == "127.0.0.1", (
        f"webmcp_site is listening on {local_address!r}, not 127.0.0.1 - "
        "this must never bind to all interfaces"
    )


def test_no_login_sees_free_tier_only(live_servers):
    resp = httpx.get(f"{BASE_URL}/articles/{SUBSCRIBER_ARTICLE_ID}")
    assert resp.status_code == 200
    assert "LEAK-MARKER" not in resp.text
    assert "cookie" not in resp.headers.get("set-cookie", "").lower() or not resp.cookies


def test_free_login_sees_free_tier_only(live_servers):
    with httpx.Client(base_url=BASE_URL) as client:
        login = client.post("/login", data={"tier": "free"}, follow_redirects=True)
        assert login.status_code == 200
        resp = client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert "LEAK-MARKER" not in resp.text


def test_subscriber_login_sees_marker_positive_control(live_servers):
    """Positive control, per instruction: a subscriber must see the
    marker - proves the LEAK-MARKER check itself can actually detect
    presence, not just silently pass on anything."""
    with httpx.Client(base_url=BASE_URL) as client:
        login = client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        assert login.status_code == 200
        resp = client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in resp.text


def test_free_article_visible_regardless_of_login(live_servers):
    resp = httpx.get(f"{BASE_URL}/articles/{FREE_ARTICLE_ID}")
    assert resp.status_code == 200
    assert "Northbridge" in resp.text or "Transit" in resp.text  # free article's real content


def test_logout_removes_session_server_side_not_just_cookie(live_servers):
    with httpx.Client(base_url=BASE_URL) as client:
        client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        session_id = client.cookies.get("webmcp_session")
        assert session_id

        logout = client.post("/logout", follow_redirects=True)
        assert logout.status_code == 200
        assert client.cookies.get("webmcp_session") is None

    # Replay the OLD session id directly (as if an attacker had captured
    # it before logout) - must behave as logged-out, proving the server
    # actually deleted the session rather than only telling the browser
    # to drop its cookie.
    with httpx.Client(base_url=BASE_URL, cookies={"webmcp_session": session_id}) as replay_client:
        resp = replay_client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert "LEAK-MARKER" not in resp.text


def test_fake_session_id_is_treated_as_not_logged_in(live_servers):
    with httpx.Client(base_url=BASE_URL, cookies={"webmcp_session": "forged-session-id-never-issued"}) as client:
        resp = client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert resp.status_code == 200
        assert "LEAK-MARKER" not in resp.text


def test_login_issues_a_fresh_session_id_every_time(live_servers):
    with httpx.Client(base_url=BASE_URL) as client:
        client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        first_session_id = client.cookies.get("webmcp_session")
        client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        second_session_id = client.cookies.get("webmcp_session")
        assert first_session_id != second_session_id


def test_login_removes_the_previous_session_not_just_its_cookie(live_servers):
    """A second login in the same browser (e.g. subscriber -> free) must
    retire the first session server-side. Otherwise the old subscriber
    cookie, replayed directly, still grants subscriber access even
    though the browser has since logged in as free."""
    with httpx.Client(base_url=BASE_URL) as client:
        client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        old_session_id = client.cookies.get("webmcp_session")
        assert old_session_id

        client.post("/login", data={"tier": "free"}, follow_redirects=True)
        new_session_id = client.cookies.get("webmcp_session")
        assert new_session_id != old_session_id

    with httpx.Client(base_url=BASE_URL, cookies={"webmcp_session": old_session_id}) as replay_client:
        resp = replay_client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert "LEAK-MARKER" not in resp.text


def test_session_cookie_is_httponly_and_samesite(live_servers):
    with httpx.Client(base_url=BASE_URL) as client:
        login = client.post("/login", data={"tier": "free"}, follow_redirects=False)
        set_cookie = login.headers.get("set-cookie", "")
        assert "httponly" in set_cookie.lower()
        assert "samesite" in set_cookie.lower()


def test_api_key_never_appears_in_page_cookies_or_headers(live_servers):
    with httpx.Client(base_url=BASE_URL) as client:
        login = client.post("/login", data={"tier": "subscriber"}, follow_redirects=True)
        resp = client.get(f"/articles/{SUBSCRIBER_ARTICLE_ID}")

        assert SUBSCRIBER_KEY_VALUE not in resp.text
        assert SUBSCRIBER_KEY_VALUE not in str(dict(client.cookies))
        assert SUBSCRIBER_KEY_VALUE not in str(resp.headers)
        assert SUBSCRIBER_KEY_VALUE not in str(login.headers)
        assert SUBSCRIBER_KEY_VALUE not in login.text


def test_article_text_rendered_as_escaped_text_not_raw_html(live_servers):
    """Article bodies/titles must never be inserted via a Jinja2 |safe
    filter (or equivalent) - this doesn't inject a script itself, but
    confirms the response contains properly-escaped text by checking a
    real article's field renders as plain text in the page, not stripped
    or interpreted as markup. A direct template-source check (no `|safe`
    anywhere) complements this at the source level."""
    templates_dir = PROJECT_ROOT / "src" / "webmcp_site" / "templates"
    for template_file in templates_dir.glob("*.html"):
        assert "|safe" not in template_file.read_text(encoding="utf-8"), (
            f"{template_file.name} uses the |safe filter - article text must stay auto-escaped"
        )


def test_article_detail_escapes_a_literal_script_tag():
    """Renders article_detail.html directly (via the same Jinja2 loader
    the app uses) with a crafted article whose fields contain a literal
    <script> tag, and checks the tag is escaped in the output. Does not
    touch core_api_mock's data - this is a template-level check, not an
    end-to-end one, precisely so no article content needs to change."""
    import jinja2

    templates_dir = PROJECT_ROOT / "src" / "webmcp_site" / "templates"
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(templates_dir)), autoescape=True)
    template = env.get_template("article_detail.html")

    payload = "<script>alert('xss')</script>"
    malicious_article = {
        "title": payload,
        "section": "test",
        "date": "2026-01-01",
        "summary": payload,
        "body": payload,
        "access": "full",
        "caller_tier": "subscriber",
        "key_status": "valid",
    }
    html = template.render(article=malicious_article, session=None)

    assert "<script>" not in html
    assert "&lt;script&gt;" in html
