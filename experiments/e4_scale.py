"""
E4 - Scale (RQ3, part 2): servers exposing 5 (the current, real tool set),
10, 50, and 100 tools (MCP tools - functions - not AI clients). Extra
tools beyond the real 5 are generated as simple dummy entries (no
parameters, pointing at core_api_mock's "/" root, which always answers)
in a separate copy's config/settings.json - nothing in this project is
changed. Measures, 30 repetitions per tool count: startup time (subprocess
spawn to first successful list_tools), a second, steady-state list_tools
call's time, and the exact byte size of the tool list's JSON
serialization (ListToolsResult.model_dump_json()).

Usage: venv\\Scripts\\python.exe experiments\\e4_scale.py \\
    --copy-root ../MCP-server-expcopy --copy-venv-python ../MCP-server-expcopy/venv/Scripts/python.exe
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
ORIGINAL_PROJECT_ROOT = THIS_DIR.parent
sys.path.insert(0, str(ORIGINAL_PROJECT_ROOT / "src"))

from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402

TOOL_COUNTS = [5, 10, 50, 100]
N_REPETITIONS = 30
MCP_PORT = 9301
CORE_API_PORT = 8000

PRISTINE_SETTINGS_COMMIT = "8c7c3a1"  # last commit in the copy before E1 touched settings.json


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
        time.sleep(0.05)
    raise RuntimeError(f"port {port} did not open in time")


def generate_settings(copy_root: Path, total_tools: int) -> None:
    pristine = subprocess.run(
        ["git", "-C", str(copy_root), "show", f"{PRISTINE_SETTINGS_COMMIT}:config/settings.json"],
        capture_output=True, text=True, check=True,
    ).stdout
    config = json.loads(pristine)
    real_count = len(config["tools"])
    n_dummy = max(0, total_tools - real_count)
    for i in range(n_dummy):
        config["tools"].append({
            "name": f"dummy_tool_{i:04d}",
            "description": f"Dummy no-op tool #{i} generated for E4 scale testing - always hits core_api_mock's root.",
            "endpoint_url": "http://127.0.0.1:8000/",
        })
    (copy_root / "config" / "settings.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"generated settings.json with {len(config['tools'])} tools ({real_count} real + {n_dummy} dummy)")


async def measure_once(copy_root: Path, copy_venv_python: Path) -> dict:
    if _port_open(CORE_API_PORT) or _port_open(MCP_PORT):
        raise RuntimeError(f"port {CORE_API_PORT} or {MCP_PORT} already in use")

    core_proc = subprocess.Popen(
        [str(copy_venv_python), "-m", "uvicorn", "src.core_api_mock.main:app",
         "--app-dir", str(copy_root), "--port", str(CORE_API_PORT)],
        cwd=copy_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    _wait_for_port(CORE_API_PORT)

    spawn_start = time.perf_counter()
    env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(MCP_PORT)}
    mcp_proc = subprocess.Popen(
        [str(copy_venv_python), "src/mcp_server/main.py"],
        cwd=copy_root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
    )
    try:
        _wait_for_port(MCP_PORT)
        url = f"http://127.0.0.1:{MCP_PORT}/mcp"
        async with streamablehttp_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result1 = await session.list_tools()
                startup_time_ms = (time.perf_counter() - spawn_start) * 1000.0

                list_tools_start = time.perf_counter()
                result2 = await session.list_tools()
                list_tools_time_ms = (time.perf_counter() - list_tools_start) * 1000.0

                size_bytes = len(result2.model_dump_json().encode("utf-8"))
                n_tools_returned = len(result2.tools)
    finally:
        mcp_proc.terminate()
        try:
            mcp_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mcp_proc.kill()
        core_proc.terminate()
        try:
            core_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            core_proc.kill()

    return {
        "startup_time_ms": startup_time_ms,
        "list_tools_time_ms": list_tools_time_ms,
        "tool_list_size_bytes": size_bytes,
        "n_tools_returned": n_tools_returned,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy-root", required=True)
    parser.add_argument("--copy-venv-python", required=True)
    parser.add_argument("--out", default="experiments/results/e4_scale.csv")
    args = parser.parse_args()

    copy_root = Path(args.copy_root).resolve()
    copy_venv_python = Path(args.copy_venv_python).resolve()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "total_tools", "repetition", "startup_time_ms", "list_tools_time_ms",
            "tool_list_size_bytes", "n_tools_returned",
        ])
        writer.writeheader()
        for total_tools in TOOL_COUNTS:
            generate_settings(copy_root, total_tools)
            for rep in range(1, N_REPETITIONS + 1):
                measurement = asyncio.run(measure_once(copy_root, copy_venv_python))
                row = {"total_tools": total_tools, "repetition": rep, **measurement}
                writer.writerow(row)
                f.flush()
                print(f"N={total_tools} rep={rep}: startup={measurement['startup_time_ms']:.1f}ms "
                      f"list_tools={measurement['list_tools_time_ms']:.3f}ms "
                      f"size={measurement['tool_list_size_bytes']}B "
                      f"returned={measurement['n_tools_returned']}")

    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
