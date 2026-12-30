"""
Step 1 of docs/research/webmcp_plan.md: a Playwright test that registers
and calls one WebMCP tool, proving the whole chain (Playwright -> the
installed system Chrome -> document.modelContext -> a page's own tool)
works end to end before anything else in this feature is built.

Per the plan: if Chrome or Playwright is not available, this test must
FAIL, not skip - there is no pytest.importorskip/skipif guard anywhere in
this file. A missing `playwright` package fails at collection (the plain
import below raises ImportError); a missing/unlaunchable Chrome fails
inside the test itself when launch_persistent_context() raises.

Never touches the user's personal Chrome profile - every launch gets its
own fresh temporary directory (removed after the test), passed explicitly
to launch_persistent_context() so the profile in use is never implicit.
Also asserts the real installed Chrome binary was used, not a
Playwright-downloaded one (channel="chrome" + no `playwright install`
ever run - confirmed by hand that C:\\Users\\<user>\\AppData\\Local\\
ms-playwright does not exist on this machine).

Chrome version and the exact flags used are recorded (not just printed)
on every run - to a file under pytest's own tmp_path, not the tracked
experiments/webmcp/results/ folder, so routine test runs never leave the
working tree dirty. See experiments/webmcp/chrome_launch.py's docstring.
"""

from __future__ import annotations

import http.server
import json
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright  # no skip guard - see module docstring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments" / "webmcp"))
from chrome_launch import WEBMCP_FEATURE_ARGS, record_chrome_launch  # noqa: E402

FIXTURES_DIR = Path(__file__).resolve().parent / "webmcp_fixtures"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FIXTURES_DIR), **kwargs)

    def log_message(self, format, *args):  # noqa: A002 - matches base class signature
        pass  # keep pytest output clean; failures still raise normally


def _start_fixture_server() -> tuple[http.server.ThreadingHTTPServer, int]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_register_and_call_one_webmcp_tool(tmp_path):
    server, port = _start_fixture_server()
    try:
        with tempfile.TemporaryDirectory(prefix="webmcp-chrome-profile-") as temp_profile_dir:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    temp_profile_dir,
                    channel="chrome",
                    headless=True,
                    args=WEBMCP_FEATURE_ARGS,
                )
                try:
                    log_line = record_chrome_launch(
                        context, headless=True, run_label="step1_echo_tool",
                        log_path=tmp_path / "chrome_launch_log.txt",
                    )
                    print(f"\n[webmcp] {log_line}")

                    page = context.new_page()
                    page.goto("chrome://version")
                    executable_path = page.inner_text("#executable_path")
                    assert "ms-playwright" not in executable_path.lower(), (
                        f"Chrome was launched from a Playwright-downloaded browser ({executable_path}), "
                        "not the installed system Chrome - this must never happen per instruction"
                    )
                    assert "chrome.exe" in executable_path.lower()

                    page.goto(f"http://127.0.0.1:{port}/echo_tool.html")
                    page.wait_for_function(
                        "window.__webmcpResult !== null || window.__webmcpError !== null",
                        timeout=5000,
                    )
                    error = page.evaluate("window.__webmcpError")
                    result_json = page.evaluate("window.__webmcpResult")

                    assert error is None, f"page raised: {error}"
                    assert result_json != "NO_MODELCONTEXT", (
                        "document.modelContext is not present - this Chrome version with "
                        f"args {WEBMCP_FEATURE_ARGS} did not expose WebMCP on a real http:// origin"
                    )
                    assert result_json != "TOOL_NOT_FOUND_AFTER_REGISTER"

                    parsed = json.loads(result_json)
                    assert parsed["toolNames"] == ["echo"]
                    assert parsed["result"] == "echo:hi"
                finally:
                    context.close()
    finally:
        server.shutdown()
        server.server_close()
