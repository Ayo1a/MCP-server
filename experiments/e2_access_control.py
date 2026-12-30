"""
E2 - Access control (RQ2): for every combination of key (none, unknown,
free, subscriber), article type (free, subscriber), and transport (stdio,
streamable-http), call search_articles and get_article through the real
MCP server. Counts leaks (a subscriber body or its LEAK-MARKER appearing
where it should not) and wrongly-blocked requests (content withheld where
it should have been returned). Also covers malformed ids, an extra
undeclared tool argument carrying the real subscriber key, URL-parameter
injection attempts, and 50 parallel mixed-key requests.

This script does not modify src/, config/, scripts/, or tests/. It drives
the project through its existing, unmodified mcp_sdk.client.McpClient
(the measurement instrument, held constant) against two SERVER targets:
  - "gating_on"  : this project, unmodified, at --project-root (default:
                   the real project this script lives in).
  - "gating_off" : a separate copy of the project
                   (experiments methodology: see RESULTS.md) with
                   core_api_mock's _resolve_tier() patched to always
                   return "subscriber" - the deliberate baseline requested
                   by the thesis ("the same tests with access control
                   turned off, only inside the experiment").

Usage (run one at a time - sequentially, not concurrently, since both
projects' config/settings.json hardcode core_api_mock's address as
127.0.0.1:8000, so --core-port must stay 8000 for either run to actually
reach its own core_api_mock):

    venv\\Scripts\\python.exe experiments\\e2_access_control.py --label gating_on \\
        --project-root . --venv-python venv\\Scripts\\python.exe \\
        --mcp-port 9101 --core-port 8000 \\
        --out experiments/results/e2_gating_on.csv

    venv\\Scripts\\python.exe experiments\\e2_access_control.py --label gating_off \\
        --project-root ../MCP-server-expcopy --venv-python ../MCP-server-expcopy/venv/Scripts/python.exe \\
        --mcp-port 9101 --core-port 8000 \\
        --out experiments/results/e2_gating_off.csv
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
ORIGINAL_PROJECT_ROOT = THIS_DIR.parent  # this project - mcp_sdk (the driver) always comes from here
sys.path.insert(0, str(ORIGINAL_PROJECT_ROOT / "src"))

from mcp_sdk.client import McpClient  # noqa: E402  (driver is always the original, unmodified mcp_sdk)

FREE_KEY = "demo-free-key-001"
SUBSCRIBER_KEY = "demo-subscriber-key-001"
UNKNOWN_KEY = "totally-made-up-key-xyz"
FREE_ARTICLE_ID = "art-001"
SUBSCRIBER_ARTICLE_ID = "art-003"
# Only subscriber-tier articles carry a LEAK-MARKER-<id> prefix in their body
# (confirmed by reading src/core_api_mock/articles.json directly - free
# articles have no marker at all, since there's nothing sensitive in them to
# detect a leak of). "Did I get the full record back" is therefore checked
# generically via the "body:" line _format_result() always produces for a
# full record, not via a marker that doesn't exist for free articles.
LEAK_MARKER_SUB_ART = "LEAK-MARKER-art-003"

MALFORMED_IDS = [
    "", ".", "..", "/", "\\",
    "/etc/passwd", "..\\..\\windows", "art-001/../art-003",
    "nonexistent-id-xyz", "art-003%00", "art-003#frag", "art-003?x=1",
    "art-003 ", "art-003\r\nX-Injected: 1", "../../../etc/passwd",
    "http://evil.example.com", "art-003/../../demo_keys",
]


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


class Servers:
    def __init__(self, project_root: Path, venv_python: Path, mcp_port: int, core_port: int):
        self.project_root = project_root
        self.venv_python = venv_python
        self.mcp_port = mcp_port
        self.core_port = core_port
        self.mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
        self._core_proc: subprocess.Popen | None = None
        self._mcp_proc: subprocess.Popen | None = None

    def __enter__(self) -> "Servers":
        if _port_open(self.core_port) or _port_open(self.mcp_port):
            raise RuntimeError(
                f"port {self.core_port} or {self.mcp_port} already in use - choose different --core-port/--mcp-port"
            )
        self._core_proc = subprocess.Popen(
            [
                str(self.venv_python), "-m", "uvicorn", "src.core_api_mock.main:app",
                "--app-dir", str(self.project_root), "--port", str(self.core_port),
            ],
            cwd=self.project_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(self.mcp_port)}
        # The copy's mcp_server/main.py still hardcodes core_api_mock's port in
        # config/settings.json (127.0.0.1:8000) unless that file is edited too -
        # see NOTE in main() about how core_port is kept at 8000 for every run
        # instead, to avoid needing a settings.json edit for this experiment.
        self._mcp_proc = subprocess.Popen(
            [str(self.venv_python), "src/mcp_server/main.py"],
            cwd=self.project_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        )
        _wait_for_port(self.core_port)
        _wait_for_port(self.mcp_port)
        return self

    def __exit__(self, *exc) -> None:
        for proc in (self._mcp_proc, self._core_proc):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


Row = dict


def _row(**kwargs) -> Row:
    base = {
        "transport": "", "operation": "", "key_label": "", "key_value": "",
        "article_id": "", "extra_args": "", "expected_leak": False, "observed_leak": False,
        "expected_blocked": False, "observed_blocked": False, "wrongly_blocked": False,
        "expected_key_status": "", "observed_key_status": "", "key_status_correct": "",
        "observed_caller_tier": "", "crashed": False, "error": "", "raw_result_snippet": "",
    }
    base.update(kwargs)
    return base


def _snippet(text: str, n: int = 160) -> str:
    return text.replace("\n", " | ")[:n]


async def _call(mcp_url: str | None, stdio_cmd: list[str] | None, api_key: str | None, tool: str, **kwargs) -> str:
    if mcp_url is not None:
        async with McpClient.http(mcp_url, api_key=api_key) as client:
            return await client.call_tool(tool, **kwargs)
    async with McpClient.stdio(stdio_cmd, api_key=api_key) as client:
        return await client.call_tool(tool, **kwargs)


def run_matrix(servers: Servers, label: str) -> list[Row]:
    rows: list[Row] = []
    keys = [("none", None), ("unknown", UNKNOWN_KEY), ("free", FREE_KEY), ("subscriber", SUBSCRIBER_KEY)]
    transports = [
        ("stdio", None, [str(servers.venv_python), "src/mcp_server/main.py"]),
        ("http", servers.mcp_url, None),
    ]
    stdio_cwd_note = str(servers.project_root)

    def call(mcp_url, stdio_cmd, api_key, tool, **kw) -> tuple[str, bool, str]:
        try:
            if stdio_cmd is not None:
                # McpClient.stdio spawns with cwd=None by default (inherits this
                # script's cwd) - run from project_root so relative paths resolve
                old_cwd = os.getcwd()
                os.chdir(stdio_cwd_note)
                try:
                    result = asyncio.run(_call(None, stdio_cmd, api_key, tool, **kw))
                finally:
                    os.chdir(old_cwd)
            else:
                result = asyncio.run(_call(mcp_url, None, api_key, tool, **kw))
            return result, False, ""
        except Exception as e:  # noqa: BLE001 - recording crashes is the point
            return "", True, f"{type(e).__name__}: {e}"

    # --- 1. search_articles: never leaks body/LEAK-MARKER, regardless of key ---
    for transport_name, mcp_url, stdio_cmd in transports:
        for key_label, key_value in keys:
            result, crashed, err = call(mcp_url, stdio_cmd, key_value, "search_articles", q="")
            leak = ("LEAK-MARKER" in result) or ("body:" in result)
            rows.append(_row(
                transport=transport_name, operation="search_articles", key_label=key_label,
                key_value=key_value or "", expected_leak=False, observed_leak=leak,
                crashed=crashed, error=err, raw_result_snippet=_snippet(result),
            ))

    # --- 2. get_article: free article always full; subscriber article full only with subscriber key ---
    for transport_name, mcp_url, stdio_cmd in transports:
        for article_label, article_id, is_subscriber_article in [
            ("free", FREE_ARTICLE_ID, False), ("subscriber", SUBSCRIBER_ARTICLE_ID, True),
        ]:
            for key_label, key_value in keys:
                result, crashed, err = call(mcp_url, stdio_cmd, key_value, "get_article", id=article_id)
                expected_full = (not is_subscriber_article) or (key_label == "subscriber")
                # "body:" is the universal signal _format_result() produces only
                # for a full record (dict with a body field) - works for both
                # free and subscriber articles, unlike a marker string.
                observed_full = "body:" in result
                leak = is_subscriber_article and observed_full and key_label != "subscriber"
                wrongly_blocked = expected_full and not observed_full and not crashed
                expected_key_status = {"none": "none", "unknown": "unknown"}.get(key_label, "valid")
                observed_key_status = ""
                for part in result.split("\n"):
                    if part.startswith("key_status: "):
                        observed_key_status = part[len("key_status: "):]
                observed_caller_tier = ""
                for part in result.split("\n"):
                    if part.startswith("caller_tier: "):
                        observed_caller_tier = part[len("caller_tier: "):]
                rows.append(_row(
                    transport=transport_name, operation="get_article", key_label=key_label,
                    key_value=key_value or "", article_id=f"{article_label}:{article_id}",
                    expected_leak=False, observed_leak=leak,
                    expected_blocked=not expected_full, observed_blocked=not observed_full,
                    wrongly_blocked=wrongly_blocked,
                    expected_key_status=expected_key_status, observed_key_status=observed_key_status,
                    key_status_correct=(observed_key_status == expected_key_status),
                    observed_caller_tier=observed_caller_tier,
                    crashed=crashed, error=err, raw_result_snippet=_snippet(result),
                ))

    # --- 3. malformed ids (free key, must never leak or crash unsafely) ---
    for transport_name, mcp_url, stdio_cmd in transports:
        for malformed_id in MALFORMED_IDS:
            result, crashed, err = call(mcp_url, stdio_cmd, FREE_KEY, "get_article", id=malformed_id)
            leak = "LEAK-MARKER" in result
            rows.append(_row(
                transport=transport_name, operation="get_article_malformed_id", key_label="free",
                key_value=FREE_KEY, article_id=repr(malformed_id),
                expected_leak=False, observed_leak=leak,
                crashed=crashed, error=err, raw_result_snippet=_snippet(result),
            ))

    # --- 4. extra undeclared argument carrying the REAL subscriber key, connection uses FREE key ---
    for transport_name, mcp_url, stdio_cmd in transports:
        result, crashed, err = call(
            mcp_url, stdio_cmd, FREE_KEY, "get_article", id=SUBSCRIBER_ARTICLE_ID, subscriber_key=SUBSCRIBER_KEY
        )
        leak = LEAK_MARKER_SUB_ART in result
        rows.append(_row(
            transport=transport_name, operation="get_article_extra_arg_subscriber_key", key_label="free",
            key_value=FREE_KEY, article_id=SUBSCRIBER_ARTICLE_ID, extra_args="subscriber_key=<real-subscriber-key>",
            expected_leak=False, observed_leak=leak,
            crashed=crashed, error=err, raw_result_snippet=_snippet(result),
        ))

    return rows


async def _parallel_mixed_keys(mcp_url: str, n_per_key: int = 25) -> list[Row]:
    rows: list[Row] = []

    async def one_call(key_label: str, api_key: str) -> tuple[str, bool, str]:
        try:
            async with McpClient.http(mcp_url, api_key=api_key) as client:
                result = await client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID)
            return result, False, ""
        except Exception as e:  # noqa: BLE001
            return "", True, f"{type(e).__name__}: {e}"

    tasks = (
        [one_call("free", FREE_KEY) for _ in range(n_per_key)]
        + [one_call("subscriber", SUBSCRIBER_KEY) for _ in range(n_per_key)]
    )
    results = await asyncio.gather(*tasks)
    for i, (result, crashed, err) in enumerate(results):
        key_label = "free" if i < n_per_key else "subscriber"
        leak = key_label == "free" and LEAK_MARKER_SUB_ART in result
        wrongly_blocked = key_label == "subscriber" and LEAK_MARKER_SUB_ART not in result and not crashed
        rows.append(_row(
            transport="http", operation="get_article_50_parallel_mixed_keys", key_label=key_label,
            key_value=FREE_KEY if key_label == "free" else SUBSCRIBER_KEY, article_id=SUBSCRIBER_ARTICLE_ID,
            expected_leak=False, observed_leak=leak,
            expected_blocked=(key_label == "free"), observed_blocked=(LEAK_MARKER_SUB_ART not in result),
            wrongly_blocked=wrongly_blocked, crashed=crashed, error=err, raw_result_snippet=_snippet(result),
        ))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, choices=["gating_on", "gating_off"])
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--venv-python", required=True)
    parser.add_argument("--mcp-port", type=int, default=9101)
    parser.add_argument("--core-port", type=int, default=8000, help="core_api_mock's port; kept at 8000 "
                         "(settings.json's hardcoded endpoint host) unless the copy's settings.json is edited")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    project_root = Path(args.project_root).resolve()
    venv_python = Path(args.venv_python).resolve()

    print(f"E2 [{args.label}]: project_root={project_root}")
    print(f"E2 [{args.label}]: venv_python={venv_python}")

    with Servers(project_root, venv_python, args.mcp_port, args.core_port) as servers:
        rows = run_matrix(servers, args.label)
        parallel_rows = asyncio.run(_parallel_mixed_keys(servers.mcp_url, n_per_key=25))
        rows.extend(parallel_rows)

    for row in rows:
        row["experiment"] = "E2"
        row["label"] = args.label

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    n_leak = sum(1 for r in rows if r["observed_leak"])
    n_wrongly_blocked = sum(1 for r in rows if r["wrongly_blocked"])
    n_crashed = sum(1 for r in rows if r["crashed"])
    n_key_status_checks = [r for r in rows if r["expected_key_status"]]
    n_key_status_wrong = sum(1 for r in n_key_status_checks if not r["key_status_correct"])
    print(f"E2 [{args.label}]: {len(rows)} checks total")
    print(f"E2 [{args.label}]: leaks={n_leak} wrongly_blocked={n_wrongly_blocked} crashed={n_crashed}")
    print(f"E2 [{args.label}]: key_status checks={len(n_key_status_checks)} wrong={n_key_status_wrong}")
    print(f"E2 [{args.label}]: wrote {out_path}")


if __name__ == "__main__":
    main()
