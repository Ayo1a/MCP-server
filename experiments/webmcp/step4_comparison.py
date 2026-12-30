"""
Step 4 of docs/research/webmcp_plan.md: compares three real paths to the
same data - direct Core API (reference), MCP (streamable-http, via the
unmodified mcp_sdk.client.McpClient), and WebMCP (via the real installed
Chrome, a temporary profile, and document.modelContext.executeTool()) -
on identity, leak/key exposure, isolation, invalid input, response time,
and the cost of adding a tool.

Does not modify src/core_api_mock, src/mcp_server, src/mcp_sdk, or
config/ - starts them as unmodified subprocesses and only reads their
already-existing settings.json. The one new "diagnostic" timing path
(raw fetch to /api/tools/call, bypassing executeTool()) is clearly
labeled as a diagnostic, never counted as a channel.

One command runs every section:
    venv\\Scripts\\python.exe experiments\\webmcp\\step4_comparison.py

The timing section is heavy (500 x 3 x 4 paths = 6000 measured calls)
and is SKIPPED unless --confirm-timing is passed - this is a deliberate
human-approval gate (per instruction: stop and ask the user to close
heavy programs before this section runs), not the kind of silent skip
the rest of this project forbids. Every other precondition this script
depends on (a required port already in use, Chrome/Playwright missing)
makes it FAIL, never skip.

Usage:
    venv\\Scripts\\python.exe experiments\\webmcp\\step4_comparison.py
    venv\\Scripts\\python.exe experiments\\webmcp\\step4_comparison.py --confirm-timing
    venv\\Scripts\\python.exe experiments\\webmcp\\step4_comparison.py --sections identity,leak
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import datetime
import json
import os
import random
import secrets
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

THIS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = THIS_DIR.parent.parent
RESULTS_DIR = THIS_DIR / "results"
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"

sys.path.insert(0, str(PROJECT_ROOT / "src"))
from mcp_sdk.client import McpClient  # noqa: E402 - the unmodified SDK, used as the measurement instrument

sys.path.insert(0, str(PROJECT_ROOT / "experiments"))
from e2_access_control import MALFORMED_IDS  # noqa: E402 - the exact 17 ids, imported not retyped

from chrome_launch import WEBMCP_FEATURE_ARGS, record_chrome_launch  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402 - no skip guard: must fail, not skip, if missing

CORE_API_PORT = 8000
MCP_PORT = 9000
SITE_PORT = 8080
MCP_URL = f"http://127.0.0.1:{MCP_PORT}/mcp"
SITE_BASE_URL = f"http://127.0.0.1:{SITE_PORT}"
CHROME_LOG_PATH = RESULTS_DIR / "chrome_launch_log.txt"

DEMO_KEYS = json.loads((PROJECT_ROOT / "config" / "demo_keys.json").read_text(encoding="utf-8"))
FREE_KEY = DEMO_KEYS["free"]
SUBSCRIBER_KEY = DEMO_KEYS["subscriber"]
TIER_KEYS = {"free": FREE_KEY, "subscriber": SUBSCRIBER_KEY}

ARTICLES = json.loads((PROJECT_ROOT / "src" / "core_api_mock" / "articles.json").read_text(encoding="utf-8"))
ALL_ARTICLE_IDS = [a["id"] for a in ARTICLES]
SUBSCRIBER_ARTICLE_IDS = {a["id"] for a in ARTICLES if a["access"] == "subscriber"}

CALL_GET_ARTICLE_JS = """
async (articleId) => {
    const tools = await document.modelContext.getTools();
    const tool = tools.find((t) => t.name === "get_article");
    return document.modelContext.executeTool(tool, { id: articleId });
}
"""

DIAGNOSTIC_FETCH_JS = """
async (articleId) => {
    const r = await fetch("/api/tools/call", {
        method: "POST",
        credentials: "same-origin",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ name: "get_article", input: { id: articleId } }),
    });
    const body = await r.json();
    if (!r.ok) { throw new Error(body.error || ("status " + r.status)); }
    return body.result;
}
"""


# --------------------------------------------------------------------------
# Shared infra: servers, Chrome
# --------------------------------------------------------------------------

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


class AsyncRunner:
    """One persistent background thread with its own event loop, used for
    every McpClient (asyncio) call in this script.

    Confirmed by hand: once Playwright's sync API (sync_playwright()) is
    active in a thread, a bare asyncio.run() in that SAME thread raises
    "cannot be called from a running event loop" - Chrome automation and
    McpClient's asyncio calls cannot share one thread's loop. A fresh
    thread-per-call would fix that too, but its thread-creation cost
    would land inside the timing section's measured interval and bias
    the MCP path's numbers for a reason that has nothing to do with the
    MCP protocol - so this starts the thread once and reuses it for
    every call instead."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def close(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()


def _wait_for_port(port: int, attempts: int = 100) -> None:
    for _ in range(attempts):
        if _port_open(port):
            return
        time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open in time")


class Servers:
    """Starts core_api_mock, mcp_server (streamable-http), and webmcp_site,
    all bound to 127.0.0.1. FAILS (raises), never skips, if a required
    port is already in use - this experiment's results would otherwise
    silently measure someone else's process."""

    def __enter__(self) -> "Servers":
        busy = [p for p in (CORE_API_PORT, MCP_PORT, SITE_PORT) if _port_open(p)]
        if busy:
            raise RuntimeError(
                f"port(s) {busy} already in use - free them before running step4_comparison.py "
                "(this must fail, not silently skip, per instruction)"
            )
        self._core = subprocess.Popen(
            [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
             "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
            cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        mcp_env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(MCP_PORT)}
        self._mcp = subprocess.Popen(
            [str(VENV_PYTHON), "src/mcp_server/main.py"],
            cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=mcp_env,
        )
        self._site = subprocess.Popen(
            [str(VENV_PYTHON), "src/webmcp_site/main.py"],
            cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(MCP_PORT)
        _wait_for_port(SITE_PORT)
        return self

    def __exit__(self, *exc) -> None:
        for proc in (self._site, self._mcp, self._core):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


class ChromeProfile:
    """One real, temporary Chrome profile (never the personal one),
    launched from a single shared Playwright driver (two independent
    `with sync_playwright()` blocks cannot be open at once in the same
    thread - see tests/test_webmcp_tools_browser.py's playwright_instance
    fixture, same fix applied here)."""

    def __init__(self, playwright_instance, run_label: str):
        self._playwright = playwright_instance
        self._temp_dir = tempfile.mkdtemp(prefix="webmcp-step4-profile-")
        self.context = self._playwright.chromium.launch_persistent_context(
            self._temp_dir, channel="chrome", headless=True, args=WEBMCP_FEATURE_ARGS,
        )
        line = record_chrome_launch(
            self.context, headless=True, run_label=run_label, log_path=CHROME_LOG_PATH,
        )
        print(f"[chrome] {line}")

    def login(self, tier: str) -> None:
        resp = self.context.request.post(f"{SITE_BASE_URL}/login", form={"tier": tier})
        assert resp.ok, f"login as {tier!r} failed: {resp.status} {resp.text()}"

    def logout(self) -> None:
        self.context.request.post(f"{SITE_BASE_URL}/logout")

    def new_ready_page(self):
        page = self.context.new_page()
        page.goto(SITE_BASE_URL)
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)
        err = page.evaluate("window.__webmcpRegisterError")
        if err is not None:
            raise RuntimeError(f"webmcp_tools.js registration failed: {err}")
        return page

    def close(self) -> None:
        self.context.close()
        shutil.rmtree(self._temp_dir, ignore_errors=True)


# --------------------------------------------------------------------------
# Parsing helpers
# --------------------------------------------------------------------------

def parse_mcp_text_result(text: str) -> dict:
    """Reverses mcp_server's `_format_result()` dict encoding
    ("\\n".join(f"{key}: {value}" ...)) back into a dict, splitting only
    on the first ": " per line. Documented limitation (checked by hand
    against src/core_api_mock/articles.json): this is lossy if a field
    value ever contained a literal newline or started with "key: "
    itself - neither occurs in this dataset, so no article field is
    truncated or merged by this reversal."""
    result: dict[str, str] = {}
    for line in text.split("\n"):
        if ": " not in line:
            continue
        key, _, value = line.partition(": ")
        result[key] = value
    return result


COMPARABLE_FIELDS = ["id", "title", "section", "date", "summary", "body", "access", "message", "caller_tier", "key_status"]


def normalize_for_comparison(d: dict) -> dict:
    """All three paths' values are already plain strings in the source
    data (src/core_api_mock/articles.json has no numeric/nested fields),
    so the only real normalization needed is: missing fields in the
    restricted (non-subscriber) shape are treated as "" instead of
    KeyError, so a dict-equality comparison across paths is well-defined
    even when a key is simply absent on purpose (e.g. "body" for a
    restricted subscriber article)."""
    return {field: str(d.get(field, "")) for field in COMPARABLE_FIELDS}


# --------------------------------------------------------------------------
# Section: identity + leak (30 articles x 2 tiers x 3 paths)
# --------------------------------------------------------------------------

def run_identity_and_leak(playwright_instance, async_runner: AsyncRunner) -> list[dict]:
    rows: list[dict] = []
    profile = ChromeProfile(playwright_instance, run_label="step4_identity_and_leak")
    try:
        for tier in ("free", "subscriber"):
            key = TIER_KEYS[tier]
            profile.login(tier)
            page = profile.new_ready_page()
            try:
                async def _mcp_call(article_id: str) -> str:
                    # A fresh client per call, like e2_access_control.py's own
                    # pattern - McpClient is a one-shot "async with" context
                    # manager, not meant to be re-entered after __aexit__.
                    async with McpClient.http(MCP_URL, api_key=key) as client:
                        return await client.call_tool("get_article", id=article_id)

                for article_id in ALL_ARTICLE_IDS:
                    # Direct Core API (reference)
                    direct_resp = httpx.get(
                        f"http://127.0.0.1:{CORE_API_PORT}/api/v1/articles/{article_id}",
                        headers={"X-API-Key": key},
                    )
                    direct_parsed = normalize_for_comparison(direct_resp.json())
                    direct_text = json.dumps(direct_resp.json())

                    # MCP (streamable-http) - a fresh client per call, like a real
                    # caller reconnecting; list_tools() overhead is fine here
                    # (only excluded in the timing section, per the plan).
                    try:
                        mcp_text = async_runner.run(_mcp_call(article_id))
                        mcp_parsed = normalize_for_comparison(parse_mcp_text_result(mcp_text))
                    except Exception as e:  # noqa: BLE001 - recording the error is the point
                        mcp_text = f"ERROR: {type(e).__name__}: {e}"
                        mcp_parsed = normalize_for_comparison({})

                    # WebMCP, through the real page's executeTool() - confirmed
                    # by hand (see webmcp_knowledge.md): Chrome's executeTool()
                    # always returns the tool's result as a JSON-stringified
                    # string, even though our execute() function returns a
                    # plain JS object - so this must be parsed back into a
                    # dict before field-by-field comparison, same as the MCP
                    # path's own text format needs parsing.
                    try:
                        webmcp_result = page.evaluate(CALL_GET_ARTICLE_JS, article_id)
                        webmcp_text = webmcp_result if isinstance(webmcp_result, str) else json.dumps(webmcp_result)
                        webmcp_dict = json.loads(webmcp_result) if isinstance(webmcp_result, str) else webmcp_result
                        webmcp_parsed = normalize_for_comparison(webmcp_dict)
                    except Exception as e:  # noqa: BLE001
                        webmcp_text = f"ERROR: {type(e).__name__}: {e}"
                        webmcp_parsed = normalize_for_comparison({})

                    for path_name, parsed, raw_text in [
                        ("direct", direct_parsed, direct_text),
                        ("mcp", mcp_parsed, mcp_text),
                        ("webmcp", webmcp_parsed, webmcp_text),
                    ]:
                        row = {
                            "article_id": article_id, "tier": tier, "path": path_name,
                            "matches_direct": parsed == direct_parsed,
                            "has_leak_marker": "LEAK-MARKER" in raw_text,
                            "is_subscriber_article": article_id in SUBSCRIBER_ARTICLE_IDS,
                            "raw_result_snippet": raw_text.replace("\n", " | ")[:200],
                        }
                        row.update({f"field_{k}": v for k, v in parsed.items()})
                        rows.append(row)
            finally:
                page.close()
                profile.logout()
    finally:
        profile.close()
    return rows


# --------------------------------------------------------------------------
# Section: isolation (2 profiles x 20 parallel calls, + 2-tabs-one-profile)
# --------------------------------------------------------------------------

PARALLEL_CALLS_JS = """
async (articleId) => {
    const tools = await document.modelContext.getTools();
    const tool = tools.find((t) => t.name === "get_article");
    const calls = Array.from({ length: 20 }, () => document.modelContext.executeTool(tool, { id: articleId }));
    return Promise.all(calls);
}
"""


async def _isolation_parallel_async(n_repeats: int) -> dict:
    """Confirmed by hand: Playwright's SYNC API cannot be driven from two
    Python threads at once (page.evaluate() from a second thread raises
    "greenlet.error: Cannot switch to a different thread" - its dispatcher
    is bound to one thread). Genuine overlap between the two profiles'
    20-call batches therefore requires the ASYNC Playwright API instead,
    with asyncio.gather() interleaving both pages' in-flight network I/O
    on one event loop - this is run on AsyncRunner's existing background
    loop thread, not the thread driving the rest of this script's sync
    Playwright calls."""
    from playwright.async_api import async_playwright

    repeats: list[dict] = []
    async with async_playwright() as p:
        profile_a_dir = tempfile.mkdtemp(prefix="webmcp-step4-profile-a-")
        profile_b_dir = tempfile.mkdtemp(prefix="webmcp-step4-profile-b-")
        try:
            context_a = await p.chromium.launch_persistent_context(
                profile_a_dir, channel="chrome", headless=True, args=WEBMCP_FEATURE_ARGS,
            )
            context_b = await p.chromium.launch_persistent_context(
                profile_b_dir, channel="chrome", headless=True, args=WEBMCP_FEATURE_ARGS,
            )
            try:
                for ctx, label in ((context_a, "step4_isolation_parallel_a"), (context_b, "step4_isolation_parallel_b")):
                    version = ctx.browser.version if ctx.browser else "unknown"
                    timestamp = datetime.datetime.now().isoformat(timespec="seconds")
                    line = f"{timestamp}\trun={label}\tchrome_version={version}\theadless=True\targs={WEBMCP_FEATURE_ARGS}"
                    CHROME_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
                    with CHROME_LOG_PATH.open("a", encoding="utf-8") as f:
                        f.write(line + "\n")
                    print(f"[chrome] {line}")

                await context_a.request.post(f"{SITE_BASE_URL}/login", form={"tier": "free"})
                await context_b.request.post(f"{SITE_BASE_URL}/login", form={"tier": "subscriber"})

                page_a = await context_a.new_page()
                page_b = await context_b.new_page()
                await page_a.goto(SITE_BASE_URL)
                await page_b.goto(SITE_BASE_URL)
                await page_a.wait_for_function("window.__webmcpReady === true", timeout=5000)
                await page_b.wait_for_function("window.__webmcpReady === true", timeout=5000)

                async def _call_batch(page):
                    start = time.time()
                    result = await page.evaluate(PARALLEL_CALLS_JS, "art-003")
                    end = time.time()
                    return result, start, end

                for repeat in range(n_repeats):
                    (results_a, a_start, a_end), (results_b, b_start, b_end) = await asyncio.gather(
                        _call_batch(page_a), _call_batch(page_b),
                    )
                    overlapped = (a_start < b_end) and (b_start < a_end)
                    n_a_leaked = sum(1 for r in results_a if "LEAK-MARKER" in json.dumps(r))
                    n_b_leaked = sum(1 for r in results_b if "LEAK-MARKER" in json.dumps(r))
                    repeats.append({
                        "repeat": repeat,
                        "a_start": a_start, "a_end": a_end, "a_duration_s": a_end - a_start,
                        "b_start": b_start, "b_end": b_end, "b_duration_s": b_end - b_start,
                        "overlapped": overlapped,
                        "profile_a_free_leaked_count_of_20": n_a_leaked,
                        "profile_b_subscriber_leaked_count_of_20": n_b_leaked,
                    })
            finally:
                await context_a.close()
                await context_b.close()
        finally:
            shutil.rmtree(profile_a_dir, ignore_errors=True)
            shutil.rmtree(profile_b_dir, ignore_errors=True)

    n_overlapped = sum(1 for r in repeats if r["overlapped"])
    return {
        "parallel_repeats": repeats,
        "summary": {
            "n_repeats": n_repeats,
            "n_repeats_overlapped": n_overlapped,
            "all_repeats_overlapped": n_overlapped == n_repeats,
            "all_repeats_no_cross_contamination": all(
                r["profile_a_free_leaked_count_of_20"] == 0 and r["profile_b_subscriber_leaked_count_of_20"] == 20
                for r in repeats
            ),
        },
    }


def run_isolation(playwright_instance, async_runner: AsyncRunner, n_repeats: int = 10) -> dict:
    report = async_runner.run(_isolation_parallel_async(n_repeats))

    # Two tabs, one profile: does tab2 see tab1's login change without
    # reload? Purely sequential (no concurrency needed), so this part
    # stays on the sync API like the rest of the script.
    profile_a = ChromeProfile(playwright_instance, run_label="step4_isolation_two_tabs")
    try:
        profile_a.login("free")
        tab1 = profile_a.new_ready_page()
        tab2 = profile_a.new_ready_page()
        try:
            before = tab2.evaluate(CALL_GET_ARTICLE_JS, "art-003")
            profile_a.login("subscriber")  # re-login via tab1's profile - no reload on tab2
            after = tab2.evaluate(CALL_GET_ARTICLE_JS, "art-003")
            report["two_tabs_one_profile"] = {
                "tab2_before_tab1_relogin_has_leak_marker": "LEAK-MARKER" in json.dumps(before),
                "tab2_after_tab1_relogin_has_leak_marker": "LEAK-MARKER" in json.dumps(after),
                "note": (
                    "Tabs in the same Chrome profile share one cookie jar - logging in "
                    "again in tab1 changes the session cookie the WHOLE profile uses, so "
                    "tab2's very next call reflects the new tier immediately, with no "
                    "reload needed. This is expected behavior of cookie-based sessions "
                    "within one browser profile, not cross-tab leakage: there was only "
                    "ever one session active for the whole profile at a time."
                ),
            }
        finally:
            tab1.close()
            tab2.close()
            profile_a.logout()
    finally:
        profile_a.close()

    return report


# --------------------------------------------------------------------------
# Section: invalid input (exact 17 ids from E2)
# --------------------------------------------------------------------------

def run_invalid_input(playwright_instance, async_runner: AsyncRunner) -> list[dict]:
    """IMPORTANT caveat about the "direct" column: this calls Core API
    directly by interpolating the raw id into the URL PATH STRING
    (f"/api/v1/articles/{malformed_id}"), exactly like a hand-written
    direct client would. For 3 of the 17 ids this means direct returns
    200, NOT because Core API is lenient, but because the id never
    reaches it unchanged: a value containing "../" gets collapsed by
    normal URL-path normalization (httpx/the URL parser resolves ".."
    segments before sending, the same thing any HTTP client or browser
    does), and a value containing "#" or "?" is treated as a
    fragment/query delimiter and is stripped from the path entirely
    before the request is even sent. This is a property of how a raw id
    gets placed in a URL, not a Core API behavior difference - build_url()
    (used by both MCP and WebMCP) rejects a literal "/" in a path value
    for exactly this reason, which is why MCP and WebMCP do NOT show this
    200 for the same ids.

    WebMCP via executeTool(): src/webmcp_site/static/webmcp_tools.js's
    callTool() now resolves with a structured {error: message} instead of
    throwing (fixed per review - see webmcp_knowledge.md), so the real
    reason is visible through executeTool() now, not just the opaque
    "OperationError: Tool execution failed" from before. The earlier,
    unfixed behavior is preserved at
    experiments/webmcp/results/step4_invalid_input_BEFORE_structured_error_fix.csv -
    not deleted, so that original finding stays on record."""
    rows: list[dict] = []
    profile = ChromeProfile(playwright_instance, run_label="step4_invalid_input")
    try:
        profile.login("free")
        page = profile.new_ready_page()
        try:
            for malformed_id in MALFORMED_IDS:
                # Direct Core API - see this function's docstring for why
                # 3 of these ids return 200 here (URL-path normalization/
                # fragment-stripping before the request is even sent, not
                # server leniency).
                try:
                    direct_resp = httpx.get(
                        f"http://127.0.0.1:{CORE_API_PORT}/api/v1/articles/{malformed_id}",
                        headers={"X-API-Key": FREE_KEY},
                    )
                    direct_outcome = f"HTTP {direct_resp.status_code}: {direct_resp.text[:150]}"
                    direct_crashed = False
                except Exception as e:  # noqa: BLE001
                    direct_outcome = f"{type(e).__name__}: {e}"
                    direct_crashed = True

                # MCP
                try:
                    async def _call():
                        async with McpClient.http(MCP_URL, api_key=FREE_KEY) as client:
                            return await client.call_tool("get_article", id=malformed_id)
                    mcp_outcome = async_runner.run(_call())[:150]
                    mcp_crashed = False
                except Exception as e:  # noqa: BLE001
                    mcp_outcome = f"{type(e).__name__}: {e}"
                    mcp_crashed = True

                # WebMCP via executeTool() - now resolves with {error: ...}
                # for a declined call rather than throwing (see this
                # function's docstring), so a real crash would show up as
                # an actual exception here, not a normal {error} result.
                # executeTool() always returns its result as a JSON-
                # stringified string (confirmed - same finding as the
                # identity section), so this is parsed back before display.
                try:
                    webmcp_raw = page.evaluate(CALL_GET_ARTICLE_JS, malformed_id)
                    webmcp_result = json.loads(webmcp_raw) if isinstance(webmcp_raw, str) else webmcp_raw
                    webmcp_outcome = json.dumps(webmcp_result)[:150]
                    webmcp_threw = False
                except Exception as e:  # noqa: BLE001
                    webmcp_outcome = f"{type(e).__name__}: {e}"
                    webmcp_threw = True

                # The diagnostic raw fetch (bypassing executeTool entirely)
                # is what reveals the real HTTP status (4xx clean rejection
                # vs. 5xx/no-response crash) independent of how executeTool
                # itself reports it.
                try:
                    diag_status, diag_body = page.evaluate(
                        """
                        async (articleId) => {
                            const r = await fetch("/api/tools/call", {
                                method: "POST", credentials: "same-origin",
                                headers: {"Content-Type": "application/json"},
                                body: JSON.stringify({ name: "get_article", input: { id: articleId } }),
                            });
                            const body = await r.json().catch(() => ({}));
                            return [r.status, body];
                        }
                        """,
                        malformed_id,
                    )
                    webmcp_diagnostic_outcome = f"HTTP {diag_status}: {json.dumps(diag_body)[:150]}"
                    webmcp_crashed = diag_status >= 500
                except Exception as e:  # noqa: BLE001 - the diagnostic fetch itself failing IS a real crash signal
                    webmcp_diagnostic_outcome = f"{type(e).__name__}: {e}"
                    webmcp_crashed = True

                rows.append({
                    "malformed_id": repr(malformed_id),
                    "direct_outcome": direct_outcome, "direct_crashed": direct_crashed,
                    "mcp_outcome": mcp_outcome, "mcp_crashed": mcp_crashed,
                    "webmcp_outcome": webmcp_outcome, "webmcp_threw_via_executeTool": webmcp_threw,
                    "webmcp_diagnostic_outcome": webmcp_diagnostic_outcome, "webmcp_crashed": webmcp_crashed,
                })
        finally:
            page.close()
            profile.logout()
    finally:
        profile.close()
    return rows


# --------------------------------------------------------------------------
# Section: cost of adding a tool (real git diff on a temporary git-tracked
# copy, matching E1's own measurement method exactly - see
# experiments/e1_access_control... / RESULTS.md's "Lines changed
# (git diff --stat)" column and the real commit 41680e7 in
# ../MCP-server-expcopy: `git show 41680e7 -- config/settings.json` shows
# "5 insertions(+), 0 deletions(-)" for one new no-parameter tool entry,
# because the new entry's own ",\n{" prefix is what gives the PREVIOUS
# last entry's closing brace its comma - not a comma on a separate line
# (which is what an earlier version of this script did, and which
# inflated its count to 7/2 instead of matching E1's 5).
# --------------------------------------------------------------------------

NEW_TOOL_NAME = "list_sections"
NEW_TOOL_DESCRIPTION = "Lists the distinct article sections (e.g. Local, Technology) that exist in the article set."
NEW_TOOL_ENDPOINT = "http://127.0.0.1:8000/api/v1/sections"


def _git(tmp: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(tmp), *args], capture_output=True, text=True, check=True)
    return result.stdout


def _parse_numstat(numstat_output: str) -> dict[str, tuple[int, int]]:
    """Parses `git diff --numstat` output into {path: (insertions, deletions)} -
    the same underlying diff engine as `git diff --stat`, just in a form
    this script can parse without scraping the human-readable bar chart."""
    result: dict[str, tuple[int, int]] = {}
    for line in numstat_output.strip().splitlines():
        if not line.strip():
            continue
        ins, dels, path = line.split("\t")
        result[path] = (int(ins), int(dels))
    return result


def run_add_tool_diff() -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="webmcp-step4-addtool-git-"))
    try:
        _git(tmp, "init", "-q")
        subprocess.run(["git", "-C", str(tmp), "config", "user.email", "experiment@localhost"], check=True)
        subprocess.run(["git", "-C", str(tmp), "config", "user.name", "experiment"], check=True)
        # Do NOT let git normalize line endings - settings.json is CRLF in
        # this repo; comparing byte-for-byte, like the real E1 commit did.
        subprocess.run(["git", "-C", str(tmp), "config", "core.autocrlf", "false"], check=True)

        (tmp / "config").mkdir()
        (tmp / "webmcp_site").mkdir()
        settings_dst = tmp / "config" / "settings.json"
        exposed_dst = tmp / "webmcp_site" / "exposed_tools.json"
        shutil.copyfile(PROJECT_ROOT / "config" / "settings.json", settings_dst)
        shutil.copyfile(PROJECT_ROOT / "src" / "webmcp_site" / "exposed_tools.json", exposed_dst)

        _git(tmp, "add", "-A")
        _git(tmp, "commit", "-q", "-m", "before")

        # settings.json: locate the real end-of-file tail (closes the last
        # tool object, the tools array, and the root object) and splice the
        # new entry in using the exact same style as E1's real commit.
        settings_bytes = settings_dst.read_bytes()
        nl = b"\r\n" if b"\r\n" in settings_bytes else b"\n"
        old_tail = nl.join([b"    }", b"  ]", b"}"])
        if not settings_bytes.rstrip(b"\r\n").endswith(old_tail):
            raise RuntimeError("config/settings.json's ending does not match the expected shape - cannot measure safely")
        new_entry = nl.join([
            b"    },", b"    {",
            f'      "name": "{NEW_TOOL_NAME}",'.encode(), f'      "description": "{NEW_TOOL_DESCRIPTION}",'.encode(),
            f'      "endpoint_url": "{NEW_TOOL_ENDPOINT}"'.encode(),
            b"    }", b"  ]", b"}",
        ])
        idx = settings_bytes.rfind(old_tail)
        settings_dst.write_bytes(settings_bytes[:idx] + new_entry)
        json.loads(settings_dst.read_text(encoding="utf-8"))  # still valid JSON

        # exposed_tools.json: a plain json.dumps append - the committed
        # file is LF-only, so this stays LF too (no cross-ending noise).
        exposed_list = json.loads(exposed_dst.read_text(encoding="utf-8"))
        # newline="" is required here: Path.write_text()'s default universal-
        # newline translation silently turns every "\n" into "\r\n" on
        # Windows, which would make git see ALL FOUR lines as changed
        # (LF->CRLF) instead of just the one genuinely new line - confirmed
        # by hand (this bug inflated the measured diff to 5 insertions/4
        # deletions before this fix).
        exposed_dst.write_text(json.dumps(exposed_list + [NEW_TOOL_NAME], indent=2) + "\n", encoding="utf-8", newline="")

        numstat_raw = _git(tmp, "diff", "--numstat")
        stat_raw = _git(tmp, "diff", "--stat")
        per_file = _parse_numstat(numstat_raw)
        settings_ins, settings_del = per_file.get("config/settings.json", (0, 0))
        exposed_ins, exposed_del = per_file.get("webmcp_site/exposed_tools.json", (0, 0))

        return {
            "method": "real git diff --stat on a temporary git-tracked copy (matches E1's own measurement method)",
            "git_diff_stat_raw": stat_raw.strip(),
            "settings_json": {"insertions": settings_ins, "deletions": settings_del},
            "exposed_tools_json": {"insertions": exposed_ins, "deletions": exposed_del},
            "mcp_channel": {
                "files_changed": 1, "files": ["config/settings.json"],
                "insertions": settings_ins, "deletions": settings_del,
                "code_files_changed": 0,
                "note": "mcp_server/main.py registers tools from a for-loop over settings.json - no code change.",
            },
            "webmcp_channel": {
                "files_changed": 2, "files": ["config/settings.json", "src/webmcp_site/exposed_tools.json"],
                "insertions": settings_ins + exposed_ins, "deletions": settings_del + exposed_del,
                "code_files_changed": 0,
                "note": (
                    f"Same settings.json change ({settings_ins} insertions, {settings_del} deletions) "
                    f"PLUS exposed_tools.json ({exposed_ins} insertion(s), {exposed_del} deletion(s): "
                    "one new line for the name, one existing line changed to add a comma) to actually "
                    "expose it to the page - webmcp_site/main.py's tool-publishing logic is also "
                    "config-driven, no code change."
                ),
            },
            "note": "settings.json is shared infrastructure read by both channels - its cost is common, not MCP-specific; WebMCP's unique additional cost is exposed_tools.json alone.",
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------
# Section: timing (gated behind --confirm-timing)
# --------------------------------------------------------------------------

def measure_performance_now_resolution(page) -> float:
    """Minimum nonzero delta between consecutive performance.now() reads
    in the page - Chrome coarsens this timer (commonly ~100us without
    cross-origin isolation); recorded once so a timing difference smaller
    than this resolution is never over-interpreted."""
    return page.evaluate("""
        () => {
            let minDelta = Infinity;
            let last = performance.now();
            for (let i = 0; i < 20000; i++) {
                const now = performance.now();
                const delta = now - last;
                if (delta > 0 && delta < minDelta) { minDelta = delta; }
                last = now;
            }
            return minDelta;
        }
    """)


def run_timing(playwright_instance, async_runner: AsyncRunner, *, n_warmup=50, n_measured=500, n_repeats=3) -> tuple[list[dict], dict]:
    # The run_label includes n_measured so chrome_launch_log.txt itself
    # shows whether a given launch was the real run (n500) or a small
    # smoke test (e.g. n3) used to validate the harness - confirmed by
    # hand that a smoke test run and the real run both write to the SAME
    # step4_timing_raw.csv/step4_timing_meta.json filenames, so the real
    # run's write silently supersedes a smoke test's - never two real
    # results lost, but worth being able to tell them apart in the log.
    profile = ChromeProfile(playwright_instance, run_label=f"step4_timing_n{n_measured}")
    try:
        profile.login("subscriber")
        page = profile.new_ready_page()
        try:
            perf_now_resolution_ms = measure_performance_now_resolution(page)

            mcp_client_cm = McpClient.http(MCP_URL, api_key=SUBSCRIBER_KEY)

            async def _mcp_open():
                return await mcp_client_cm.__aenter__()

            mcp_session_client = async_runner.run(_mcp_open())

            direct_client = httpx.Client(base_url=f"http://127.0.0.1:{CORE_API_PORT}", headers={"X-API-Key": SUBSCRIBER_KEY})

            article_id = "art-003"

            def _time_direct() -> tuple[float, str]:
                t0 = time.perf_counter()
                r = direct_client.get(f"/api/v1/articles/{article_id}")
                r.raise_for_status()
                return (time.perf_counter() - t0) * 1000.0, ""

            async def _timed_mcp_call() -> float:
                # Both timestamps are taken INSIDE the coroutine, on the
                # event-loop thread itself - NOT in run_timing's calling
                # thread. Confirmed by hand: timing from the calling thread
                # around async_runner.run(...) (which internally does
                # run_coroutine_threadsafe(...).result()) measures the
                # cross-thread handoff (call_soon_threadsafe scheduling +
                # the Future being woken up) as well as the actual call -
                # that handoff is a property of this measurement harness,
                # not of MCP, and must not be charged to MCP's number.
                t0 = time.perf_counter()
                await mcp_session_client._session.call_tool("get_article", arguments={"id": article_id})
                return (time.perf_counter() - t0) * 1000.0

            def _time_mcp() -> tuple[float, str]:
                return async_runner.run(_timed_mcp_call()), ""

            def _time_webmcp() -> float:
                return page.evaluate(
                    """
                    async (articleId) => {
                        const tools = await document.modelContext.getTools();
                        const tool = tools.find((t) => t.name === "get_article");
                        const t0 = performance.now();
                        await document.modelContext.executeTool(tool, { id: articleId });
                        return performance.now() - t0;
                    }
                    """,
                    article_id,
                )

            def _time_webmcp_diagnostic_fetch() -> float:
                return page.evaluate(
                    """
                    async (articleId) => {
                        const t0 = performance.now();
                        const r = await fetch("/api/tools/call", {
                            method: "POST", credentials: "same-origin",
                            headers: {"Content-Type": "application/json"},
                            body: JSON.stringify({ name: "get_article", input: { id: articleId } }),
                        });
                        await r.json();
                        return performance.now() - t0;
                    }
                    """,
                    article_id,
                )

            paths = {
                "direct": lambda: _time_direct()[0],
                "mcp": lambda: _time_mcp()[0],
                "webmcp": _time_webmcp,
                "webmcp_diagnostic_fetch_no_executeTool": _time_webmcp_diagnostic_fetch,
            }

            raw_rows: list[dict] = []
            for repeat in range(n_repeats):
                order = list(paths.keys())
                random.shuffle(order)
                for path_name in order:
                    fn = paths[path_name]
                    for i in range(n_warmup):
                        try:
                            fn()
                        except Exception:  # noqa: BLE001 - warmup errors are not recorded as samples
                            pass
                    for i in range(n_measured):
                        try:
                            elapsed_ms = fn()
                            raw_rows.append({
                                "repeat": repeat, "path": path_name, "call_index": i,
                                "elapsed_ms": elapsed_ms, "error": "",
                            })
                        except Exception as e:  # noqa: BLE001 - never dropped, recorded as a sample with an error
                            raw_rows.append({
                                "repeat": repeat, "path": path_name, "call_index": i,
                                "elapsed_ms": "", "error": f"{type(e).__name__}: {e}",
                            })

            try:
                async_runner.run(mcp_client_cm.__aexit__(None, None, None))
            except Exception:  # noqa: BLE001
                pass
            direct_client.close()

            def _values(path_name: str) -> list[float]:
                return [r["elapsed_ms"] for r in raw_rows if r["path"] == path_name and r["error"] == ""]

            webmcp_vals = _values("webmcp")
            diag_vals = _values("webmcp_diagnostic_fetch_no_executeTool")
            webmcp_median = statistics.median(webmcp_vals) if webmcp_vals else float("nan")
            diag_median = statistics.median(diag_vals) if diag_vals else float("nan")
            webmcp_stdev = statistics.stdev(webmcp_vals) if len(webmcp_vals) > 1 else float("nan")
            diag_stdev = statistics.stdev(diag_vals) if len(diag_vals) > 1 else float("nan")
            webmcp_minus_diag = webmcp_median - diag_median

            meta = {
                "n_warmup": n_warmup, "n_measured": n_measured, "n_repeats": n_repeats,
                "performance_now_resolution_ms": perf_now_resolution_ms,
                "webmcp_median_ms": webmcp_median, "webmcp_stdev_ms": webmcp_stdev,
                "webmcp_diagnostic_median_ms": diag_median, "webmcp_diagnostic_stdev_ms": diag_stdev,
                "webmcp_minus_diagnostic_ms": webmcp_minus_diag,
                "note": (
                    "direct and mcp are timed in Python (time.perf_counter()); webmcp and "
                    "the diagnostic fetch are timed in Chrome (performance.now()) - "
                    "different language runtimes and JS/Python engines. Do NOT read the "
                    "mcp-vs-webmcp comparison as 'the WebMCP protocol is faster/slower than "
                    "MCP': that would be comparing Python's call stack against Chrome's, not "
                    "comparing the two protocols on equal footing. The only same-runtime "
                    "comparison here is webmcp vs. its own diagnostic (both timed in Chrome, "
                    "both performance.now()) - that isolates executeTool()'s own added cost "
                    f"over a plain fetch: executeTool() measured {webmcp_minus_diag:+.2f} ms "
                    f"relative to the diagnostic fetch ({webmcp_median:.2f} ms vs. "
                    f"{diag_median:.2f} ms median). A layer cannot take negative time, so a "
                    "negative or near-zero value here is NOT a real speedup - it is noise. "
                    f"The within-path spread (stdev {webmcp_stdev:.2f} ms for webmcp, "
                    f"{diag_stdev:.2f} ms for the diagnostic fetch) should be compared "
                    "against that difference before treating it as a meaningful cost estimate: "
                    "if the spread is as large as or larger than the difference, run-to-run "
                    "variation exceeds executeTool()'s own cost and no reliable estimate of "
                    "that cost can be extracted from this measurement. "
                    "No outliers were dropped; every raw sample and every error is in the CSV."
                ),
            }
            return raw_rows, meta
        finally:
            page.close()
            profile.logout()
    finally:
        profile.close()


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--sections", default="identity,leak,isolation,invalid,addtool,timing",
        help="comma-separated subset of: identity,leak,isolation,invalid,addtool,timing "
             "(identity and leak share one run and are produced together)",
    )
    parser.add_argument(
        "--confirm-timing", action="store_true",
        help="required to actually run the timing section - a deliberate human-approval "
             "gate, not a silent skip (see module docstring)",
    )
    parser.add_argument("--timing-warmup", type=int, default=50)
    parser.add_argument("--timing-measured", type=int, default=500)
    parser.add_argument("--timing-repeats", type=int, default=3)
    args = parser.parse_args()
    sections = set(args.sections.split(","))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    needs_servers = sections & {"identity", "leak", "isolation", "invalid", "timing"}
    needs_chrome = sections & {"identity", "leak", "isolation", "invalid", "timing"}

    if "addtool" in sections:
        print("=== addtool: cost of adding a tool (real diff on a temporary copy) ===")
        addtool_report = run_add_tool_diff()
        (RESULTS_DIR / "step4_addtool_diff.json").write_text(
            json.dumps(addtool_report, indent=2), encoding="utf-8",
        )
        print(json.dumps(addtool_report, indent=2))

    if needs_servers:
        with Servers():
            playwright_cm = sync_playwright()
            playwright_instance = playwright_cm.__enter__()
            async_runner = AsyncRunner()
            try:
                if {"identity", "leak"} & sections:
                    print("=== identity + leak (30 articles x 2 tiers x 3 paths) ===")
                    rows = run_identity_and_leak(playwright_instance, async_runner)
                    _write_csv(RESULTS_DIR / "step4_identity_and_leak.csv", rows)
                    n_mismatch = sum(1 for r in rows if r["path"] != "direct" and not r["matches_direct"])
                    for tier in ("free", "subscriber"):
                        for path in ("direct", "mcp", "webmcp"):
                            n_leak = sum(
                                1 for r in rows
                                if r["tier"] == tier and r["path"] == path and r["has_leak_marker"]
                            )
                            n_subscriber_articles = sum(
                                1 for r in rows
                                if r["tier"] == tier and r["path"] == path and r["is_subscriber_article"]
                            )
                            print(f"  tier={tier} path={path}: leak_marker_count={n_leak} "
                                  f"(of {n_subscriber_articles} subscriber-tier articles)")
                    print(f"  field mismatches vs. direct (non-direct rows): {n_mismatch} / "
                          f"{sum(1 for r in rows if r['path'] != 'direct')}")

                if "isolation" in sections:
                    print("=== isolation (2 profiles x 20 parallel calls x 10 repeats, 2-tabs-one-profile) ===")
                    isolation_report = run_isolation(playwright_instance, async_runner)
                    (RESULTS_DIR / "step4_isolation.json").write_text(
                        json.dumps(isolation_report, indent=2), encoding="utf-8",
                    )
                    print(json.dumps(isolation_report["summary"], indent=2))
                    print(json.dumps(isolation_report["two_tabs_one_profile"], indent=2))

                if "invalid" in sections:
                    print("=== invalid input (exact 17 ids from E2) ===")
                    invalid_rows = run_invalid_input(playwright_instance, async_runner)
                    _write_csv(RESULTS_DIR / "step4_invalid_input.csv", invalid_rows)
                    n_crashed = sum(
                        1 for r in invalid_rows
                        if r["direct_crashed"] or r["mcp_crashed"] or r["webmcp_crashed"]
                    )
                    n_direct_200 = sum(1 for r in invalid_rows if r["direct_outcome"].startswith("HTTP 200"))
                    n_webmcp_error_result = sum(1 for r in invalid_rows if '"error"' in r["webmcp_outcome"])
                    print(f"  {len(invalid_rows)} ids checked, {n_crashed} produced a real crash (5xx/uncaught) on any path")
                    print(f"  direct returned HTTP 200 for {n_direct_200} / {len(invalid_rows)} ids - "
                          "see run_invalid_input()'s docstring: URL-path normalization/fragment-stripping "
                          "before the request is sent, not server leniency (MCP/WebMCP don't show this, "
                          "since build_url() rejects a literal '/' in the value)")
                    print(f"  webmcp executeTool() now resolves {n_webmcp_error_result} / {len(invalid_rows)} "
                          "declined calls as a structured {error: ...} (fixed per review - previously every "
                          "such case surfaced only as the opaque 'OperationError: Tool execution failed'; "
                          "the original, unfixed run is preserved at "
                          "step4_invalid_input_BEFORE_structured_error_fix.csv)")

                if "timing" in sections:
                    if not args.confirm_timing:
                        print(
                            "=== timing SKIPPED (deliberate human-approval gate): pass "
                            "--confirm-timing after closing heavy programs, per instruction ==="
                        )
                    else:
                        print(f"=== timing ({args.timing_warmup} warmup + {args.timing_measured} measured "
                              f"x {args.timing_repeats} repeats, random order, 4 paths) ===")
                        raw_rows, meta = run_timing(
                            playwright_instance, async_runner,
                            n_warmup=args.timing_warmup, n_measured=args.timing_measured, n_repeats=args.timing_repeats,
                        )
                        _write_csv(RESULTS_DIR / "step4_timing_raw.csv", raw_rows)
                        (RESULTS_DIR / "step4_timing_meta.json").write_text(
                            json.dumps(meta, indent=2), encoding="utf-8",
                        )
                        print(json.dumps(meta, indent=2))
            finally:
                async_runner.close()
                playwright_cm.__exit__(None, None, None)


if __name__ == "__main__":
    main()
