"""
Saves two real screenshots of the WebMCP live demo page (/demo) - one
logged in as free, one as subscriber - same article (the default,
art-004, the bike-lane-expansion article used throughout this
project's manual client runs) and the same window size for both, to
docs/research/screenshots/. No image editing: these are raw Playwright
screenshots of the actual rendered page, nothing drawn on top and
nothing cropped after the fact.

Before saving, each page's own text is scanned for the real demo key
values and rejected if found - this project's own key-exposure
guarantee, checked again right before writing evidence.

Usage:
    venv\\Scripts\\python.exe experiments\\webmcp\\save_demo_screenshots.py
"""

from __future__ import annotations

import json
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
from playwright.sync_api import sync_playwright  # noqa: E402 - no skip guard: must fail, not skip, if missing

CORE_API_PORT = 8000
SITE_PORT = 8080
SITE_BASE_URL = f"http://127.0.0.1:{SITE_PORT}"
CHROME_LOG_PATH = THIS_DIR / "results" / "chrome_launch_log.txt"
SCREENSHOTS_DIR = PROJECT_ROOT / "docs" / "research" / "screenshots"
VIEWPORT = {"width": 1000, "height": 750}

DEMO_KEYS = json.loads((PROJECT_ROOT / "config" / "demo_keys.json").read_text(encoding="utf-8"))
REAL_KEY_VALUES = [DEMO_KEYS["free"], DEMO_KEYS["subscriber"]]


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


def _capture_one(context, tier: str | None, out_path: Path) -> None:
    page = context.new_page()
    try:
        page.set_viewport_size(VIEWPORT)
        if tier is not None:
            context.request.post(f"{SITE_BASE_URL}/login", form={"tier": tier})
        page.goto(f"{SITE_BASE_URL}/demo")
        page.wait_for_function("window.__webmcpReady === true", timeout=5000)

        page.click("#demo-call-button")
        page.wait_for_function(
            "!document.getElementById('demo-result').textContent.startsWith('Calling')", timeout=5000,
        )

        page_text = page.inner_text("body")
        for key_value in REAL_KEY_VALUES:
            if key_value in page_text:
                raise RuntimeError(f"refusing to save screenshot: a real demo key appears on the page ({out_path})")

        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out_path))
        print(f"saved {out_path}")
    finally:
        page.close()
        if tier is not None:
            context.request.post(f"{SITE_BASE_URL}/logout")


def main() -> None:
    busy = [p for p in (CORE_API_PORT, SITE_PORT) if _port_open(p)]
    if busy:
        raise RuntimeError(f"port(s) {busy} already in use - free them before running this script")

    core_api = subprocess.Popen(
        [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
         "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    site = subprocess.Popen(
        [str(VENV_PYTHON), "src/webmcp_site/main.py"],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    temp_profile_dir = tempfile.mkdtemp(prefix="webmcp-screenshots-profile-")
    try:
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(SITE_PORT)

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                temp_profile_dir, channel="chrome", headless=True, args=WEBMCP_FEATURE_ARGS,
            )
            try:
                line = record_chrome_launch(
                    context, headless=True, run_label="save_demo_screenshots", log_path=CHROME_LOG_PATH,
                )
                print(f"[chrome] {line}")

                _capture_one(context, "free", SCREENSHOTS_DIR / "webmcp_demo_free.png")
                _capture_one(context, "subscriber", SCREENSHOTS_DIR / "webmcp_demo_subscriber.png")
            finally:
                context.close()
    finally:
        shutil.rmtree(temp_profile_dir, ignore_errors=True)
        for name, proc in (("webmcp_site", site), ("core_api_mock", core_api)):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
