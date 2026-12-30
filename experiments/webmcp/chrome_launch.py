"""
Shared Chrome-launch configuration for the WebMCP work (tests/
test_webmcp_playwright.py, and the step-4 comparison experiments in this
folder) - one place for the flags that make document.modelContext
available, so every run uses exactly the same configuration and records
it the same way.

Findings from manual verification (2026-12-30), not yet written up
elsewhere:
- document.modelContext is NOT exposed on an about:blank-origin page
  (confirmed: Playwright's page.set_content() loads about:blank) even
  with --enable-features=WebMCP set. It IS exposed when the same HTML is
  served over a real http:// origin. Every WebMCP page in this project is
  therefore served over real HTTP, never injected via set_content().
- executeTool()'s first argument must be the Tool object returned by
  getTools() (found via .find(t => t.name === ...)), not a plain name
  string - passing a string raises "TypeError: parameter 1 is not of
  type 'Tool'".
- Playwright's own default launch args include a competing
  --enable-features=... entry; in practice this did NOT end up blocking
  WebMCP once the page was served over real HTTP (see above) - no
  ignore_default_args workaround was needed. Kept here as plain args.

Never uses the user's personal Chrome profile - every launch takes an
explicit, caller-provided temporary user_data_dir.

Logging destination is always explicit (`log_path`), never a hardcoded
default pointing at the tracked experiments/webmcp/results/ folder - a
hardcoded path there would get a new line appended every time the
ordinary pytest suite runs, leaving the working tree permanently dirty.
Routine test runs (tests/test_webmcp_playwright.py) pass a path under
pytest's own tmp_path (deleted after the test, never committed). Only the
step-4 comparison experiments, run deliberately and infrequently, pass the
real experiments/webmcp/results/chrome_launch_log.txt path so that record
is actually kept alongside the results it describes.
"""

from __future__ import annotations

import datetime
from pathlib import Path

WEBMCP_FEATURE_ARGS: list[str] = ["--enable-features=WebMCP"]

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def record_chrome_launch(context_or_browser, *, headless: bool, run_label: str, log_path: Path) -> str:
    """Appends one line recording the exact Chrome version and flags used
    for this run to `log_path` - "record the exact Chrome version and
    flags in every run", literally. Returns the line written, so callers
    can also print/assert on it. `log_path` is required and must be
    supplied explicitly by the caller (see module docstring for which
    path a routine test vs. a real experiment should use)."""
    browser = getattr(context_or_browser, "browser", None) or context_or_browser
    version = browser.version
    timestamp = datetime.datetime.now().isoformat(timespec="seconds")
    line = (
        f"{timestamp}\trun={run_label}\tchrome_version={version}\t"
        f"headless={headless}\targs={WEBMCP_FEATURE_ARGS}"
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line
