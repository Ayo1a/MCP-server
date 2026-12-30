"""
Step 3 of docs/research/webmcp_plan.md: real end-to-end tests of tool
registration and tool calling, driven through the actual installed
system Chrome (never the personal profile) via Playwright - not plain
httpx calls - because what matters here is what document.modelContext
actually sees and can call on a real page, and how the server's Origin
check behaves against a genuine browser request (including a real
cross-origin and a real null-Origin POST, neither of which a plain httpx
client can produce the way a browser does).

No skip guard for a missing Chrome/Playwright, per the plan: this must
FAIL, not skip, if they are unavailable (the plain `from playwright...`
import below raises ImportError with no try/except around it). The only
skip is "port already in use", matching every other e2e file in this
project.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright  # no skip guard - see module docstring

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
SITE_PORT = 8080
SITE_BASE_URL = f"http://127.0.0.1:{SITE_PORT}"
FIXTURES_DIR = Path(__file__).resolve().parent / "webmcp_fixtures"

SUBSCRIBER_ARTICLE_ID = "art-003"
SUBSCRIBER_KEY_VALUE = "demo-subscriber-key-001"
CORE_API_INTERNAL_URL_FRAGMENT = "127.0.0.1:8000"

sys.path.insert(0, str(PROJECT_ROOT / "experiments" / "webmcp"))
from chrome_launch import WEBMCP_FEATURE_ARGS, record_chrome_launch  # noqa: E402

CALL_GET_ARTICLE_JS = """
async (articleId) => {
    const tools = await document.modelContext.getTools();
    const tool = tools.find((t) => t.name === "get_article");
    return document.modelContext.executeTool(tool, { id: articleId });
}
"""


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


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FIXTURES_DIR), **kwargs)

    def log_message(self, format, *args):  # noqa: A002
        pass


def _start_fixture_server() -> tuple[http.server.ThreadingHTTPServer, int]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _wait_for_frame_with_url_prefix(page, url_prefix: str, attempts: int = 50):
    for _ in range(attempts):
        for frame in page.frames:
            if frame.url.startswith(url_prefix):
                return frame
        time.sleep(0.1)
    raise AssertionError(f"no frame navigated to {url_prefix!r} in time")


@pytest.fixture(scope="module")
def live_servers():
    if _port_open(CORE_API_PORT) or _port_open(SITE_PORT):
        pytest.skip(
            f"port {CORE_API_PORT} or {SITE_PORT} already in use - skipping real "
            "webmcp tool-registration browser tests to avoid colliding with an "
            "already-running server"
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
        _wait_for_port(SITE_PORT)
        yield
    finally:
        _stop(site)
        _stop(core_api)


@pytest.fixture(scope="module")
def playwright_instance():
    """One shared Playwright driver for the whole module - the sync API
    does not support two independent `with sync_playwright()` blocks open
    at once in the same thread (confirmed by hand: the second one raised
    "using Playwright Sync API inside the asyncio loop"), so both Chrome
    fixtures below launch their own browser context from this one."""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="module")
def chrome_context(playwright_instance, tmp_path_factory):
    temp_profile_dir = tempfile.mkdtemp(prefix="webmcp-chrome-profile-")
    try:
        context = playwright_instance.chromium.launch_persistent_context(
            temp_profile_dir, channel="chrome", headless=True, args=WEBMCP_FEATURE_ARGS,
        )
        try:
            log_path = tmp_path_factory.mktemp("chrome_log") / "chrome_launch_log.txt"
            log_line = record_chrome_launch(
                context, headless=True, run_label="step3_tool_registration", log_path=log_path,
            )
            print(f"\n[webmcp] {log_line}")
            yield context
        finally:
            context.close()
    finally:
        shutil.rmtree(temp_profile_dir, ignore_errors=True)


@pytest.fixture(scope="module")
def chrome_context_without_webmcp_flag(playwright_instance, tmp_path_factory):
    """A second, separate Chrome instance launched with NO WebMCP feature
    flag at all - proves the site degrades gracefully (document.
    modelContext simply absent) rather than depending on the flag to
    function as an ordinary site."""
    temp_profile_dir = tempfile.mkdtemp(prefix="webmcp-chrome-profile-no-flag-")
    try:
        context = playwright_instance.chromium.launch_persistent_context(
            temp_profile_dir, channel="chrome", headless=True, args=[],
        )
        try:
            log_path = tmp_path_factory.mktemp("chrome_log_no_flag") / "chrome_launch_log.txt"
            log_line = record_chrome_launch(
                context, headless=True, run_label="step4_fix_no_webmcp_flag", log_path=log_path,
            )
            print(f"\n[webmcp] {log_line}")
            yield context
        finally:
            context.close()
    finally:
        shutil.rmtree(temp_profile_dir, ignore_errors=True)


def test_exactly_two_tools_registered_by_default(live_servers, chrome_context):
    page = chrome_context.new_page()
    try:
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        assert page.evaluate("window.__webmcpRegisterError") is None

        tool_names = page.evaluate(
            "async () => (await document.modelContext.getTools()).map((t) => t.name)"
        )
        assert sorted(tool_names) == ["get_article", "search_articles"]
    finally:
        page.close()


def test_third_tool_added_only_via_a_temporary_exposed_tools_copy(live_servers, chrome_context, tmp_path):
    """The real, committed exposed_tools.json is never touched - a third
    tool (check_core_api_health, already defined in settings.json but not
    normally exposed) appears only because this test points a second,
    throwaway site process at a temporary copy of the file."""
    temp_exposed = tmp_path / "exposed_tools_with_third.json"
    temp_exposed.write_text(
        json.dumps(["search_articles", "get_article", "check_core_api_health"]), encoding="utf-8",
    )

    extra_port = 8082
    env = dict(os.environ)
    env["WEBMCP_PORT"] = str(extra_port)
    env["WEBMCP_EXPOSED_TOOLS_PATH"] = str(temp_exposed)

    proc = subprocess.Popen(
        [str(VENV_PYTHON), "src/webmcp_site/main.py"], cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
    )
    try:
        _wait_for_port(extra_port)
        page = chrome_context.new_page()
        try:
            page.goto(f"http://127.0.0.1:{extra_port}/")
            page.wait_for_function("window.__webmcpReady === true", timeout=5000)
            tool_names = page.evaluate(
                "async () => (await document.modelContext.getTools()).map((t) => t.name)"
            )
            assert sorted(tool_names) == ["check_core_api_health", "get_article", "search_articles"]
        finally:
            page.close()
    finally:
        _stop(proc)

    # The committed file in the repo must still list only the original two.
    real_exposed = json.loads((PROJECT_ROOT / "src" / "webmcp_site" / "exposed_tools.json").read_text(encoding="utf-8"))
    assert real_exposed == ["search_articles", "get_article"]


def test_free_and_subscriber_see_correct_leak_marker_via_executeTool(live_servers, chrome_context):
    page = chrome_context.new_page()
    try:
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        free_result = page.evaluate(CALL_GET_ARTICLE_JS, SUBSCRIBER_ARTICLE_ID)
        assert "LEAK-MARKER" not in json.dumps(free_result)

        chrome_context.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})
        page.reload()
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        subscriber_result = page.evaluate(CALL_GET_ARTICLE_JS, SUBSCRIBER_ARTICLE_ID)
        assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in json.dumps(subscriber_result)
    finally:
        chrome_context.request.post(f"{SITE_BASE_URL}/logout")
        page.close()


def test_logout_in_open_page_drops_next_call_to_free_tier(live_servers, chrome_context):
    page = chrome_context.new_page()
    try:
        chrome_context.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        subscriber_result = page.evaluate(CALL_GET_ARTICLE_JS, SUBSCRIBER_ARTICLE_ID)
        assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in json.dumps(subscriber_result)

        chrome_context.request.post(f"{SITE_BASE_URL}/logout")  # no page reload - same open page

        after_logout_result = page.evaluate(CALL_GET_ARTICLE_JS, SUBSCRIBER_ARTICLE_ID)
        assert "LEAK-MARKER" not in json.dumps(after_logout_result)
    finally:
        page.close()


def test_execute_tool_surfaces_the_real_error_reason_not_just_a_generic_one(live_servers, chrome_context):
    """Chrome's executeTool() wraps ANY rejection from a tool's execute()
    into the same generic "OperationError: Tool execution failed" - a
    caller cannot tell a validation error from a not-found from anything
    else this way (confirmed by hand). webmcp_tools.js's callTool()
    therefore resolves with a structured {error: message} instead of
    throwing, so the real reason IS visible through executeTool() -
    mirroring how an MCP tool reports an error as text, not as an
    exception."""
    page = chrome_context.new_page()
    try:
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        raw_result = page.evaluate(
            """
            async () => {
                const tools = await document.modelContext.getTools();
                const tool = tools.find((t) => t.name === "get_article");
                return document.modelContext.executeTool(tool, { id: "" });
            }
            """
        )
        # executeTool() always returns its result as a JSON-stringified
        # string, even though execute() itself resolves with a plain
        # object (the same finding as the identity section) - so this
        # must be parsed back into a dict first.
        result = json.loads(raw_result)
        assert "error" in result
        assert "invalid input" in result["error"].lower()
    finally:
        page.close()


def test_unlisted_tool_rejected_even_though_defined_in_settings(live_servers, chrome_context):
    """check_core_api_health exists in config/settings.json but is not in
    the committed exposed_tools.json, so it can't be registered through
    document.modelContext at all - calling the one tool-call endpoint
    directly (still from inside the real page, same-origin fetch) is how
    this rejection is exercised."""
    page = chrome_context.new_page()
    try:
        page.goto(SITE_BASE_URL)
        status, body = page.evaluate(
            """async () => {
                const r = await fetch("/api/tools/call", {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {"Content-Type": "application/json"},
                    body: JSON.stringify({name: "check_core_api_health", input: {}}),
                });
                return [r.status, await r.json()];
            }"""
        )
        assert status == 403
        assert "not exposed" in body["error"]
    finally:
        page.close()


def test_foreign_origin_post_is_rejected(live_servers, chrome_context):
    fixture_server, fixture_port = _start_fixture_server()
    try:
        page = chrome_context.new_page()
        try:
            page.goto(f"http://127.0.0.1:{fixture_port}/foreign_origin_post.html?port={SITE_PORT}")
            page.wait_for_function("document.body.innerText.length > 0", timeout=5000)
            assert "missing or foreign Origin" in page.inner_text("body")
        finally:
            page.close()
    finally:
        fixture_server.shutdown()
        fixture_server.server_close()


def test_null_origin_post_is_rejected(live_servers, chrome_context):
    """This sends a literal 'Origin: null' header (via a sandboxed iframe
    with no allow-same-origin, which gives it an opaque origin) - NOT the
    same thing as no Origin header at all. The header-absent case is
    tested separately, over plain httpx, in
    test_webmcp_site.py::test_tool_call_with_missing_origin_header_entirely_is_rejected
    (a real browser cannot be made to omit the header the way httpx can)."""
    fixture_server, fixture_port = _start_fixture_server()
    try:
        page = chrome_context.new_page()
        try:
            page.goto(f"http://127.0.0.1:{fixture_port}/null_origin_post.html?port={SITE_PORT}")
            frame = _wait_for_frame_with_url_prefix(page, f"{SITE_BASE_URL}/api/tools/call")
            assert "missing or foreign Origin" in frame.inner_text("body")
        finally:
            page.close()
    finally:
        fixture_server.shutdown()
        fixture_server.server_close()


def test_site_works_normally_in_chrome_without_the_webmcp_flag(live_servers, chrome_context_without_webmcp_flag):
    """No --enable-features=WebMCP at all: document.modelContext must be
    absent, and the one JS file must no-op rather than error - the site
    (list page, login, article page) must still work as an ordinary
    page, since WebMCP is additive, never required."""
    page = chrome_context_without_webmcp_flag.new_page()
    try:
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        assert page.evaluate("window.__webmcpRegisterError") is None
        assert page.evaluate("typeof document.modelContext") == "undefined"
        assert "demo, not a real authentication system" in page.inner_text("body")

        chrome_context_without_webmcp_flag.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})
        page.goto(f"{SITE_BASE_URL}/articles/{SUBSCRIBER_ARTICLE_ID}")
        assert f"LEAK-MARKER-{SUBSCRIBER_ARTICLE_ID}" in page.inner_text("body")
    finally:
        chrome_context_without_webmcp_flag.request.post(f"{SITE_BASE_URL}/logout")
        page.close()


def test_demo_page_free_shows_no_leak_marker(live_servers, chrome_context):
    page = chrome_context.new_page()
    try:
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        page.goto(f"{SITE_BASE_URL}/demo")
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        # demo.html's own poll loop (not Playwright's wait above) is what
        # actually flips this div visible, up to ~50ms after __webmcpReady -
        # wait for the real DOM state, not just the flag, to avoid a race.
        page.wait_for_selector("#demo-available-area", state="visible", timeout=5000)

        page.click("#demo-call-button")
        page.wait_for_function(
            "!document.getElementById('demo-result').textContent.startsWith('Calling')", timeout=5000,
        )
        assert "LEAK-MARKER" not in page.inner_text("#demo-result")
    finally:
        page.close()


def test_demo_page_subscriber_shows_leak_marker(live_servers, chrome_context):
    page = chrome_context.new_page()
    try:
        chrome_context.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})
        page.goto(f"{SITE_BASE_URL}/demo")
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        page.wait_for_selector("#demo-available-area", state="visible", timeout=5000)

        page.click("#demo-call-button")
        page.wait_for_function(
            "!document.getElementById('demo-result').textContent.startsWith('Calling')", timeout=5000,
        )
        assert "LEAK-MARKER" in page.inner_text("#demo-result")
    finally:
        chrome_context.request.post(f"{SITE_BASE_URL}/logout")
        page.close()


def test_demo_page_without_webmcp_flag_shows_the_explanation(live_servers, chrome_context_without_webmcp_flag):
    page = chrome_context_without_webmcp_flag.new_page()
    try:
        page.goto(f"{SITE_BASE_URL}/demo")
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        page.wait_for_selector("#demo-unavailable", state="visible", timeout=5000)

        assert not page.is_visible("#demo-available-area")
        explanation = page.inner_text("#demo-unavailable")
        assert "--enable-features=WebMCP" in explanation
    finally:
        page.close()


def test_no_key_or_internal_url_anywhere(live_servers, chrome_context):
    page = chrome_context.new_page()
    seen_response_bodies: list[str] = []

    def _on_response(response):
        try:
            seen_response_bodies.append(response.text())
        except Exception:
            pass  # non-text or already-consumed response - not a source of leakage we can read anyway

    page.on("response", _on_response)
    try:
        login_response = chrome_context.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        page.evaluate(CALL_GET_ARTICLE_JS, SUBSCRIBER_ARTICLE_ID)

        page_html = page.content()
        js_source = page.evaluate("fetch('/static/webmcp_tools.js').then((r) => r.text())")
        local_storage = page.evaluate("JSON.stringify(window.localStorage)")
        session_storage = page.evaluate("JSON.stringify(window.sessionStorage)")
        cookies_dump = json.dumps(chrome_context.cookies())

        haystacks = [
            page_html, js_source, local_storage, session_storage, cookies_dump, login_response.text(),
        ] + seen_response_bodies

        for haystack in haystacks:
            assert SUBSCRIBER_KEY_VALUE not in haystack
            assert CORE_API_INTERNAL_URL_FRAGMENT not in haystack
    finally:
        chrome_context.request.post(f"{SITE_BASE_URL}/logout")
        page.close()
