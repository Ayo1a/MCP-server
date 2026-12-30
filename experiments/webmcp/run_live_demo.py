"""
One command for a live WebMCP demo: starts core_api_mock and webmcp_site
(both bound to 127.0.0.1), opens the real installed Chrome - a temporary
profile only, never the personal one - with the WebMCP feature flag, at
the /demo page, and waits. On exit (Ctrl+C, or Chrome closed) it stops
only the two server processes and removes the temporary Chrome profile
it created - nothing else on the machine is touched.

Fails clearly (does not start anything) if port 8000 or 8080 is already
in use - this must never silently reuse or interfere with an
already-running server.

Usage:
    venv\\Scripts\\python.exe experiments\\webmcp\\run_live_demo.py
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = THIS_DIR.parent.parent
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"

sys.path.insert(0, str(THIS_DIR))
from chrome_launch import WEBMCP_FEATURE_ARGS, record_chrome_launch  # noqa: E402

CORE_API_PORT = 8000
SITE_PORT = 8080
SITE_BASE_URL = f"http://127.0.0.1:{SITE_PORT}"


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


def _wait_for_port(port: int, attempts: int = 100) -> None:
    for _ in range(attempts):
        if _port_open(port):
            return
        time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open in time")


def main() -> None:
    busy = [p for p in (CORE_API_PORT, SITE_PORT) if _port_open(p)]
    if busy:
        print(f"ERROR: port(s) {busy} already in use - free them before running the live demo.")
        print("This script never reuses or interferes with an already-running server.")
        sys.exit(1)

    print(f"Starting core_api_mock on 127.0.0.1:{CORE_API_PORT} ...")
    core_api = subprocess.Popen(
        [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
         "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(f"Starting webmcp_site on 127.0.0.1:{SITE_PORT} ...")
    site = subprocess.Popen(
        [str(VENV_PYTHON), "src/webmcp_site/main.py"],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    temp_profile_dir = tempfile.mkdtemp(prefix="webmcp-live-demo-profile-")
    # Chrome launch is logged to a temp file, not the tracked
    # experiments/webmcp/results/chrome_launch_log.txt - this script runs
    # interactively, possibly many times, and would otherwise dirty the
    # working tree on every live demo (same reasoning as the test suite's
    # own routine-vs-experiment logging split - see chrome_launch.py).
    temp_chrome_log_path = Path(tempfile.mkdtemp(prefix="webmcp-live-demo-log-")) / "chrome_launch_log.txt"
    playwright_cm = None
    context = None
    try:
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(SITE_PORT)

        from playwright.sync_api import sync_playwright  # imported late: only needed once servers are confirmed up

        playwright_cm = sync_playwright()
        playwright_instance = playwright_cm.__enter__()
        context = playwright_instance.chromium.launch_persistent_context(
            temp_profile_dir, channel="chrome", headless=False, args=WEBMCP_FEATURE_ARGS,
        )
        line = record_chrome_launch(
            context, headless=False, run_label="live_demo", log_path=temp_chrome_log_path,
        )
        print(f"[chrome] {line}")

        # Reuse the context's own initial blank tab (launch_persistent_context
        # always starts with exactly one open page - confirmed by hand) instead
        # of opening a second one with new_page().
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(f"{SITE_BASE_URL}/demo")
        print(f"\nLive demo open at {SITE_BASE_URL}/demo - a real, temporary Chrome profile (never your personal one).")
        print("Press Ctrl+C, or just close the Chrome window, to stop the demo and shut down both servers.\n")

        # Confirmed by hand: a bare time.sleep() loop here never notices the
        # window being closed - Playwright's sync API only processes
        # incoming events (like the page/context actually closing) while a
        # Playwright call such as wait_for_timeout() is in progress; a plain
        # time.sleep() starves it, so context.pages stays stale forever (a
        # real browser killed mid-loop was still reported as 1 open page
        # 30+ seconds later). page.wait_for_timeout() keeps that dispatch
        # alive and raises once the page/context is actually gone - caught
        # below as the "window was closed" signal, same as Ctrl+C.
        while True:
            try:
                page.wait_for_timeout(500)
            except Exception:  # noqa: BLE001 - "Target page, context or browser has been closed"
                print("Chrome window closed - shutting down.")
                break
    except KeyboardInterrupt:
        print("\nStopping (Ctrl+C) ...")
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass
        if playwright_cm is not None:
            try:
                playwright_cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(temp_profile_dir, ignore_errors=True)
        shutil.rmtree(temp_chrome_log_path.parent, ignore_errors=True)

        for name, proc in (("webmcp_site", site), ("core_api_mock", core_api)):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            print(f"Stopped {name}.")


if __name__ == "__main__":
    main()
