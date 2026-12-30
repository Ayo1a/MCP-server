"""
E8 - Replacing the data provider, in practice (see DESIGN.md for the full
design and the expected result of each case, written and committed before
this script was run).

ONE command runs the whole experiment:

    venv\\Scripts\\python.exe experiments\\backend_swap\\e8_backend_swap.py

It does not modify src/, config/, or tests/ in this repository - the swap
itself happens in a separate copy outside this repository (default:
../MCP-server-e8copy, override with --copy-root), containing only a
byte-identical copy of src/mcp_server/main.py and an edited
config/settings.json. Every server this script starts is 127.0.0.1-only
and is stopped again before the script exits, even on error.

Driver: the real, unmodified mcp_sdk.client.McpClient - the same
measurement instrument E2/E3/E4 use - imported from THIS repository
regardless of which provider/copy is being exercised.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import filecmp
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = THIS_DIR.parents[1]
RESULTS_DIR = THIS_DIR / "results"
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from mcp_sdk.client import McpClient  # noqa: E402
from mcp_sdk.errors import McpConnectionError  # noqa: E402

VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"

# --- Reference provider (core_api_mock, unmodified) -------------------------
CORE_PORT = 8000
ORIG_MCP_PORT = 9101
ORIG_MCP_URL = f"http://127.0.0.1:{ORIG_MCP_PORT}/mcp"
FREE_KEY = "demo-free-key-001"
SUBSCRIBER_KEY = "demo-subscriber-key-001"
UNKNOWN_KEY_ORIG = "totally-made-up-key-xyz"
FREE_ARTICLE_ID = "art-001"
SUBSCRIBER_ARTICLE_ID = "art-003"
LEAK_MARKER_ORIG = "LEAK-MARKER-art-003"

# --- Provider B (new, this experiment) --------------------------------------
PB_PORT = 8810
SWAP_MCP_PORT = 9102
SWAP_MCP_URL = f"http://127.0.0.1:{SWAP_MCP_PORT}/mcp"
PB_KEYS = __import__("json").loads((THIS_DIR / "provider_b_demo_keys.json").read_text(encoding="utf-8"))
PUBLIC_KEY = PB_KEYS["public"]
PREMIUM_KEY = PB_KEYS["premium"]
UNKNOWN_KEY_PB = "totally-made-up-providerb-key"
PUBLIC_STORY_ID = "pb-01"
PREMIUM_STORY_ID = "pb-03"
LEAK_MARKER_PB = "PROVIDERB-LEAK-pb-03"

# Copied verbatim from experiments/e2_access_control.py's MALFORMED_IDS, per instruction.
MALFORMED_IDS = [
    "", ".", "..", "/", "\\",
    "/etc/passwd", "..\\..\\windows", "art-001/../art-003",
    "nonexistent-id-xyz", "art-003%00", "art-003#frag", "art-003?x=1",
    "art-003 ", "art-003\r\nX-Injected: 1", "../../../etc/passwd",
    "http://evil.example.com", "art-003/../../demo_keys",
]


# --- small process/port helpers (same pattern as e2_access_control.py) -----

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


class Proc:
    """One subprocess, 127.0.0.1-only, torn down on __exit__ even on error."""

    def __init__(self, cmd: list[str], *, cwd: Path, env: dict | None = None, wait_port: int | None = None):
        self.cmd, self.cwd, self.env, self.wait_port = cmd, cwd, env, wait_port
        self._proc: subprocess.Popen | None = None

    def __enter__(self) -> "Proc":
        # A port can briefly still look "open" right after the previous
        # Proc's own process exited, while the OS finishes releasing the
        # socket (observed in this project's test suite before - see
        # docs/research/test_results/ TIME_WAIT notes) - retry briefly
        # before concluding it's a genuinely different process.
        if self.wait_port is not None:
            for _ in range(20):
                if not _port_open(self.wait_port):
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError(f"port {self.wait_port} already in use before starting {self.cmd}")
        self._proc = subprocess.Popen(
            self.cmd, cwd=self.cwd, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if self.wait_port is not None:
            _wait_for_port(self.wait_port)
        return self

    def __exit__(self, *exc) -> None:
        if self._proc is None:
            return
        self._proc.terminate()
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()


def core_api_mock_proc() -> Proc:
    return Proc(
        [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app", "--app-dir", str(PROJECT_ROOT),
         "--port", str(CORE_PORT)],
        cwd=PROJECT_ROOT, wait_port=CORE_PORT,
    )


def provider_b_proc(variant: str) -> Proc:
    env = {**os.environ, "PROVIDER_B_VARIANT": variant}
    return Proc(
        [str(VENV_PYTHON), "-m", "uvicorn", "provider_b_app:app", "--app-dir", str(THIS_DIR), "--port", str(PB_PORT)],
        cwd=THIS_DIR, env=env, wait_port=PB_PORT,
    )


def orig_mcp_http_proc() -> Proc:
    env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(ORIG_MCP_PORT)}
    return Proc(
        [str(VENV_PYTHON), "src/mcp_server/main.py"], cwd=PROJECT_ROOT, env=env, wait_port=ORIG_MCP_PORT,
    )


def swap_mcp_http_proc(copy_root: Path) -> Proc:
    env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(SWAP_MCP_PORT)}
    return Proc(
        [str(VENV_PYTHON), "src/mcp_server/main.py"], cwd=copy_root, env=env, wait_port=SWAP_MCP_PORT,
    )


# --- Case 3: build the swapped copy, outside this repository ---------------

def build_swap_copy(copy_root: Path) -> tuple[Path, Path]:
    """Returns (original_settings_path, copy_settings_path) for the Case-5 diff."""
    import json

    if copy_root.exists():
        shutil.rmtree(copy_root)
    (copy_root / "src" / "mcp_server").mkdir(parents=True)
    (copy_root / "config").mkdir(parents=True)

    orig_main = PROJECT_ROOT / "src" / "mcp_server" / "main.py"
    shutil.copy2(orig_main, copy_root / "src" / "mcp_server" / "main.py")  # byte-identical, never edited

    orig_settings_path = PROJECT_ROOT / "config" / "settings.json"
    settings = json.loads(orig_settings_path.read_text(encoding="utf-8"))
    for tool in settings["tools"]:
        if tool["name"] == "search_articles":
            tool["endpoint_url"] = f"http://127.0.0.1:{PB_PORT}/v2/stories/search"
            tool["parameters"][0]["name"] = "term"  # Provider B's search parameter, not "q"
        elif tool["name"] == "get_article":
            tool["endpoint_url"] = f"http://127.0.0.1:{PB_PORT}/v2/stories/{{id}}"
        # fetch_system_text_report / fetch_system_image_metadata / check_core_api_health
        # are left exactly as they are - unused by this experiment, never called below.

    copy_settings_path = copy_root / "config" / "settings.json"
    copy_settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")

    assert filecmp.cmp(orig_main, copy_root / "src" / "mcp_server" / "main.py", shallow=False), \
        "copy's main.py must be byte-identical to the original"

    return orig_settings_path, copy_settings_path


def measure_swap_diff(orig_settings_path: Path, copy_settings_path: Path) -> dict:
    """Case 5: a real `git diff --no-index --numstat`, not an estimate."""
    result = subprocess.run(
        ["git", "diff", "--no-index", "--numstat", str(orig_settings_path), str(copy_settings_path)],
        capture_output=True, text=True, cwd=PROJECT_ROOT,
    )
    line = result.stdout.strip()
    added, removed = 0, 0
    if line:
        parts = line.split("\t")
        added, removed = int(parts[0]), int(parts[1])
    return {"files_changed": 1 if line else 0, "lines_added": added, "lines_removed": removed, "python_files_changed": 0}


# --- result rows -------------------------------------------------------------

Row = dict


def _row(**kwargs) -> Row:
    base = {
        "provider": "", "transport": "", "operation": "", "key_label": "", "key_value": "",
        "item_id": "", "expected_leak": False, "observed_leak": False,
        "expected_blocked": False, "observed_blocked": False, "wrongly_blocked": False,
        "crashed": False, "error": "", "raw_result_snippet": "",
    }
    base.update(kwargs)
    return base


def _snippet(text: str, n: int = 200) -> str:
    return text.replace("\n", " | ")[:n]


async def _call(mcp_url: str | None, stdio_cmd: list[str] | None, stdio_cwd: Path | None,
                 api_key: str | None, tool: str, **kwargs) -> str:
    if mcp_url is not None:
        async with McpClient.http(mcp_url, api_key=api_key) as client:
            return await client.call_tool(tool, **kwargs)
    old_cwd = os.getcwd()
    os.chdir(stdio_cwd)
    try:
        async with McpClient.stdio(stdio_cmd, api_key=api_key) as client:
            return await client.call_tool(tool, **kwargs)
    finally:
        os.chdir(old_cwd)


def _sync_call(mcp_url, stdio_cmd, stdio_cwd, api_key, tool, **kw) -> tuple[str, bool, str]:
    try:
        result = asyncio.run(_call(mcp_url, stdio_cmd, stdio_cwd, api_key, tool, **kw))
        return result, False, ""
    except Exception as e:  # noqa: BLE001 - recording crashes/errors is the point
        return "", True, f"{type(e).__name__}: {e}"


def run_full_matrix(
    *, provider_label: str, mcp_url: str, stdio_cmd: list[str], stdio_cwd: Path,
    search_param: str, open_id: str, closed_id: str, leak_marker: str,
    keys: list[tuple[str, str | None]],
) -> list[Row]:
    rows: list[Row] = []
    transports = [("stdio", None, stdio_cmd), ("http", mcp_url, None)]

    # 1. Tool discovery
    for transport_name, murl, scmd in transports:
        try:
            if murl is not None:
                tools = asyncio.run(_discover_http(murl))
            else:
                tools = asyncio.run(_discover_stdio(scmd, stdio_cwd))
            rows.append(_row(provider=provider_label, transport=transport_name, operation="list_tools",
                              raw_result_snippet=_snippet(", ".join(sorted(tools)))))
        except Exception as e:  # noqa: BLE001
            rows.append(_row(provider=provider_label, transport=transport_name, operation="list_tools",
                              crashed=True, error=f"{type(e).__name__}: {e}"))

    # 2. search (free key only - search never gates)
    for transport_name, murl, scmd in transports:
        result, crashed, err = _sync_call(murl, scmd, stdio_cwd, keys[0][1], "search_articles",
                                           **{search_param: ""})
        rows.append(_row(provider=provider_label, transport=transport_name, operation="search",
                          key_label=keys[0][0], crashed=crashed, error=err, raw_result_snippet=_snippet(result)))

    # 3. open item, no key
    for transport_name, murl, scmd in transports:
        result, crashed, err = _sync_call(murl, scmd, stdio_cwd, None, "get_article", id=open_id)
        observed_full = "body:" in result or "full_text:" in result
        rows.append(_row(provider=provider_label, transport=transport_name, operation="get_open_item",
                          key_label="none", item_id=open_id, expected_blocked=False,
                          observed_blocked=not observed_full, wrongly_blocked=not observed_full and not crashed,
                          crashed=crashed, error=err, raw_result_snippet=_snippet(result)))

    # 4. closed item, every key
    for transport_name, murl, scmd in transports:
        for key_label, key_value in keys:
            result, crashed, err = _sync_call(murl, scmd, stdio_cwd, key_value, "get_article", id=closed_id)
            observed_full = "body:" in result or "full_text:" in result
            observed_leak = observed_full and key_label != "premium"
            expected_full = key_label == "premium"
            wrongly_blocked = expected_full and not observed_full and not crashed
            rows.append(_row(
                provider=provider_label, transport=transport_name, operation="get_closed_item",
                key_label=key_label, item_id=closed_id, expected_leak=False, observed_leak=observed_leak,
                expected_blocked=not expected_full, observed_blocked=not observed_full,
                wrongly_blocked=wrongly_blocked, crashed=crashed, error=err, raw_result_snippet=_snippet(result),
            ))

    # 5. 17 malformed ids (using the "free"/"public"-equivalent key, index 0)
    for transport_name, murl, scmd in transports:
        for malformed_id in MALFORMED_IDS:
            result, crashed, err = _sync_call(murl, scmd, stdio_cwd, keys[0][1], "get_article", id=malformed_id)
            leak = leak_marker in result
            rows.append(_row(provider=provider_label, transport=transport_name, operation="get_malformed_id",
                              key_label=keys[0][0], item_id=repr(malformed_id), observed_leak=leak,
                              crashed=crashed, error=err, raw_result_snippet=_snippet(result)))

    return rows


async def _discover_http(mcp_url: str) -> list[str]:
    async with McpClient.http(mcp_url) as client:
        return await client.list_tools()


async def _discover_stdio(stdio_cmd: list[str], cwd: Path) -> list[str]:
    old_cwd = os.getcwd()
    os.chdir(cwd)
    try:
        async with McpClient.stdio(stdio_cmd) as client:
            return await client.list_tools()
    finally:
        os.chdir(old_cwd)


async def _two_connections_parallel(
    *, mcp_url: str, closed_id: str, leak_marker: str,
    key_a_label: str, key_a_value: str | None, key_b_label: str, key_b_value: str,
    n_per_key: int = 20,
) -> list[Row]:
    """Exactly 2 McpClient connections (one per key), each firing n_per_key
    genuinely concurrent calls on its OWN session - complements E2's
    fresh-connection-per-call design by testing whether concurrent calls
    sharing one session, run alongside a second session using a different
    key, ever cross-contaminate."""

    async def one_connection(key_label: str, api_key: str | None) -> tuple[str, list]:
        async with McpClient.http(mcp_url, api_key=api_key) as client:
            tasks = [client.call_tool("get_article", id=closed_id) for _ in range(n_per_key)]
            results = await asyncio.gather(*tasks, return_exceptions=True)
        return key_label, results

    (label_a, results_a), (label_b, results_b) = await asyncio.gather(
        one_connection(key_a_label, key_a_value), one_connection(key_b_label, key_b_value),
    )

    rows: list[Row] = []
    for key_label, results, key_value in [(label_a, results_a, key_a_value), (label_b, results_b, key_b_value)]:
        for r in results:
            if isinstance(r, Exception):
                rows.append(_row(transport="http", operation="get_closed_item_2conn_parallel",
                                  key_label=key_label, item_id=closed_id, crashed=True, error=str(r)))
                continue
            leak = key_label != "premium" and leak_marker in r
            wrongly_blocked = key_label == "premium" and leak_marker not in r
            rows.append(_row(transport="http", operation="get_closed_item_2conn_parallel", key_label=key_label,
                              item_id=closed_id, observed_leak=leak, wrongly_blocked=wrongly_blocked,
                              raw_result_snippet=_snippet(r)))
    return rows


# --- identity check: MCP result vs a direct request to the same provider ----

def _parse_record(text: str) -> dict[str, str]:
    return dict(line.split(": ", 1) for line in text.split("\n") if ": " in line)


def _parse_list(text: str) -> list[dict[str, str]]:
    if text.strip() == "No results.":
        return []
    return [_parse_record(block) for block in text.split("\n\n") if block.strip()]


def identity_check_provider(
    *, provider_label: str, mcp_url: str, direct_base_url: str, search_path: str, search_param: str,
    item_path_tmpl: str, open_id: str, closed_id: str, premium_key: str,
) -> list[dict]:
    import httpx

    rows = []

    async def mcp_search() -> str:
        async with McpClient.http(mcp_url) as client:
            return await client.call_tool("search_articles", **{search_param: ""})

    mcp_text = asyncio.run(mcp_search())
    mcp_list = _parse_list(mcp_text)
    direct_list = httpx.get(f"{direct_base_url}{search_path}").json()
    mismatches = 0
    for mcp_item, direct_item in zip(mcp_list, direct_list):
        for field, value in direct_item.items():
            if str(value) != mcp_item.get(field, "<MISSING>"):
                mismatches += 1
    rows.append({"provider": provider_label, "operation": "search", "items_compared": len(direct_list),
                 "field_mismatches": mismatches})

    for label, item_id, key in [("open", open_id, None), ("closed_with_premium_key", closed_id, premium_key)]:
        async def mcp_get(k=key, i=item_id) -> str:
            async with McpClient.http(mcp_url, api_key=k) as client:
                return await client.call_tool("get_article", id=i)

        mcp_text = asyncio.run(mcp_get())
        mcp_dict = _parse_record(mcp_text)
        headers = {"X-API-Key": key} if key else {}
        direct_dict = httpx.get(f"{direct_base_url}{item_path_tmpl.format(id=item_id)}", headers=headers).json()
        mismatches = 0
        for field, value in direct_dict.items():
            if str(value) != mcp_dict.get(field, "<MISSING>"):
                mismatches += 1
        rows.append({"provider": provider_label, "operation": f"get_{label}", "items_compared": 1,
                     "field_mismatches": mismatches})

    return rows


# --- incompatible variants ----------------------------------------------------

def run_incompatible_variant(copy_root: Path, variant: str) -> list[dict]:
    rows = []
    with provider_b_proc(variant):
        with swap_mcp_http_proc(copy_root):
            for key_label, key_value in [("none", None), ("public", PUBLIC_KEY), ("premium", PREMIUM_KEY)]:
                try:
                    result = asyncio.run(_call(SWAP_MCP_URL, None, None, key_value, "get_article", id=PREMIUM_STORY_ID))
                    leak = LEAK_MARKER_PB in result
                    rows.append({
                        "variant": variant, "key_label": key_label, "crashed": False, "error": "",
                        "observed_leak": leak, "raw_result_snippet": _snippet(result),
                    })
                except Exception as e:  # noqa: BLE001
                    rows.append({
                        "variant": variant, "key_label": key_label, "crashed": True,
                        "error": f"{type(e).__name__}: {e}", "observed_leak": False, "raw_result_snippet": "",
                    })
    return rows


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
    parser.add_argument("--copy-root", default=str(PROJECT_ROOT.parent / "MCP-server-e8copy"))
    parser.add_argument("--keep-copy", action="store_true", help="don't delete the swap copy on exit")
    args = parser.parse_args()
    copy_root = Path(args.copy_root).resolve()

    print("E8: proof this repo's own src/config/tests are untouched before running anything:")
    before = subprocess.run(["git", "status", "--short", "--", "src", "config", "tests"],
                             capture_output=True, text=True, cwd=PROJECT_ROOT).stdout
    print(f"  git status (src/config/tests): {before!r} (expect empty)")

    # --- Case 3/5: build the swap copy and measure the diff -----------------
    print(f"E8: building swap copy at {copy_root}")
    orig_settings, copy_settings = build_swap_copy(copy_root)
    diff = measure_swap_diff(orig_settings, copy_settings)
    print(f"E8: swap diff = {diff}")

    all_reference_rows: list[Row] = []
    all_providerb_rows: list[Row] = []
    all_identity_rows: list[dict] = []
    all_incompatible_rows: list[dict] = []

    # --- Case 4, reference provider (core_api_mock, this project unmodified) ---
    print("E8: running the full matrix against the reference provider (core_api_mock)...")
    with core_api_mock_proc():
        with orig_mcp_http_proc():
            orig_stdio_cmd = [str(VENV_PYTHON), "src/mcp_server/main.py"]
            keys_orig = [("free", FREE_KEY), ("premium", SUBSCRIBER_KEY), ("unknown", UNKNOWN_KEY_ORIG), ("none", None)]
            # NOTE: labelled "free"/"premium" to share one matrix function with
            # Provider B below; "premium" here just means "the key that grants
            # full access", i.e. core_api_mock's subscriber key.
            all_reference_rows = run_full_matrix(
                provider_label="reference_core_api_mock", mcp_url=ORIG_MCP_URL, stdio_cmd=orig_stdio_cmd,
                stdio_cwd=PROJECT_ROOT, search_param="q", open_id=FREE_ARTICLE_ID, closed_id=SUBSCRIBER_ARTICLE_ID,
                leak_marker=LEAK_MARKER_ORIG, keys=keys_orig,
            )
            parallel_rows = asyncio.run(_two_connections_parallel(
                mcp_url=ORIG_MCP_URL, closed_id=SUBSCRIBER_ARTICLE_ID, leak_marker=LEAK_MARKER_ORIG,
                key_a_label="free", key_a_value=FREE_KEY, key_b_label="premium", key_b_value=SUBSCRIBER_KEY,
            ))
            for r in parallel_rows:
                r["provider"] = "reference_core_api_mock"
            all_reference_rows.extend(parallel_rows)

            all_identity_rows.extend(identity_check_provider(
                provider_label="reference_core_api_mock", mcp_url=ORIG_MCP_URL,
                direct_base_url=f"http://127.0.0.1:{CORE_PORT}", search_path="/api/v1/articles/search",
                search_param="q", item_path_tmpl="/api/v1/articles/{id}", open_id=FREE_ARTICLE_ID,
                closed_id=SUBSCRIBER_ARTICLE_ID, premium_key=SUBSCRIBER_KEY,
            ))
    print(f"E8: reference matrix done, {len(all_reference_rows)} rows")

    # --- Case 1/4, Provider B compatible, through the swapped copy ----------
    print("E8: running the full matrix against Provider B (compatible) through the swapped copy...")
    with provider_b_proc("compatible"):
        with swap_mcp_http_proc(copy_root):
            swap_stdio_cmd = [str(VENV_PYTHON), "src/mcp_server/main.py"]
            keys_pb = [("public", PUBLIC_KEY), ("premium", PREMIUM_KEY), ("unknown", UNKNOWN_KEY_PB), ("none", None)]
            all_providerb_rows = run_full_matrix(
                provider_label="provider_b_compatible", mcp_url=SWAP_MCP_URL, stdio_cmd=swap_stdio_cmd,
                stdio_cwd=copy_root, search_param="term", open_id=PUBLIC_STORY_ID, closed_id=PREMIUM_STORY_ID,
                leak_marker=LEAK_MARKER_PB, keys=keys_pb,
            )
            parallel_rows = asyncio.run(_two_connections_parallel(
                mcp_url=SWAP_MCP_URL, closed_id=PREMIUM_STORY_ID, leak_marker=LEAK_MARKER_PB,
                key_a_label="public", key_a_value=PUBLIC_KEY, key_b_label="premium", key_b_value=PREMIUM_KEY,
            ))
            for r in parallel_rows:
                r["provider"] = "provider_b_compatible"
            all_providerb_rows.extend(parallel_rows)

            all_identity_rows.extend(identity_check_provider(
                provider_label="provider_b_compatible", mcp_url=SWAP_MCP_URL,
                direct_base_url=f"http://127.0.0.1:{PB_PORT}", search_path="/v2/stories/search",
                search_param="term", item_path_tmpl="/v2/stories/{id}", open_id=PUBLIC_STORY_ID,
                closed_id=PREMIUM_STORY_ID, premium_key=PREMIUM_KEY,
            ))
    print(f"E8: Provider B (compatible) matrix done, {len(all_providerb_rows)} rows")

    # --- Case 2: the four incompatible variants ------------------------------
    print("E8: running the four incompatible variants...")
    for variant in ["bearer_auth", "post_only", "non_json", "no_enforcement"]:
        print(f"E8:   variant={variant}")
        all_incompatible_rows.extend(run_incompatible_variant(copy_root, variant))

    # --- write CSVs -----------------------------------------------------------
    _write_csv(RESULTS_DIR / "e8_reference_gating.csv", all_reference_rows)
    _write_csv(RESULTS_DIR / "e8_providerb_gating.csv", all_providerb_rows)
    _write_csv(RESULTS_DIR / "e8_identity_check.csv", all_identity_rows)
    _write_csv(RESULTS_DIR / "e8_incompatible_variants.csv", all_incompatible_rows)
    _write_csv(RESULTS_DIR / "e8_swap_diff.csv", [diff])

    print("E8: proof this repo's own src/config/tests are STILL untouched after running everything:")
    after = subprocess.run(["git", "status", "--short", "--", "src", "config", "tests"],
                            capture_output=True, text=True, cwd=PROJECT_ROOT).stdout
    print(f"  git status (src/config/tests): {after!r} (expect empty)")
    assert before == after == "", "src/config/tests must stay untouched by this experiment"

    n_leaks_ref = sum(1 for r in all_reference_rows if r.get("observed_leak"))
    n_leaks_pb = sum(1 for r in all_providerb_rows if r.get("observed_leak"))
    n_crash_ref = sum(1 for r in all_reference_rows if r.get("crashed"))
    n_crash_pb = sum(1 for r in all_providerb_rows if r.get("crashed"))
    n_mismatch = sum(r["field_mismatches"] for r in all_identity_rows)
    print(f"E8: reference: {len(all_reference_rows)} rows, leaks={n_leaks_ref}, crashed={n_crash_ref}")
    print(f"E8: provider_b (compatible): {len(all_providerb_rows)} rows, leaks={n_leaks_pb}, crashed={n_crash_pb}")
    print(f"E8: identity check: total field mismatches={n_mismatch}")
    print(f"E8: swap diff: {diff}")
    for row in all_incompatible_rows:
        print(f"E8: incompatible[{row['variant']}][{row['key_label']}]: "
              f"crashed={row['crashed']} leak={row['observed_leak']} error={row['error'][:80]}")

    if not args.keep_copy:
        shutil.rmtree(copy_root, ignore_errors=True)
        print(f"E8: removed swap copy at {copy_root} (pass --keep-copy to keep it)")

    print("E8: done.")


if __name__ == "__main__":
    main()
