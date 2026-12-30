"""
E3 - Performance (RQ3): direct HTTP to the Core API vs. MCP over stdio vs.
MCP over streamable-http, with connections reused equally in all three
(one connection per repetition, not one per call). 50 warm-up calls then
500 measured calls per condition, repeated 3 times with the condition
order randomized each repetition. Connection setup time is measured
separately from per-call latency. McpClient.call_tool() issues an extra
list_tools request on every call (confirmed by reading
src/mcp_sdk/client.py:95-96/100-105) - measured both with that overhead
(via the public McpClient.call_tool()) and without it (calling the
underlying mcp ClientSession.call_tool() directly, bypassing the
list_tools check - a measurement-only bypass, nothing in mcp_sdk is
changed).

Does not modify src/, config/, scripts/, or tests/. Uses this project,
unmodified, as both the backend (core_api_mock) and the MCP server
(mcp_server) - no separate copy needed, since nothing is changed.

Usage: venv\\Scripts\\python.exe experiments\\e3_performance.py
"""

from __future__ import annotations

import asyncio
import csv
import os
import random
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from mcp_sdk.client import McpClient  # noqa: E402

VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
MCP_HTTP_PORT = 9201
MCP_SERVER_URL = f"http://127.0.0.1:{MCP_HTTP_PORT}/mcp"
CORE_API_URL = f"http://127.0.0.1:{CORE_API_PORT}/"
N_WARMUP = 50
N_MEASURED = 500
N_REPETITIONS = 3
TOOL_NAME = "check_core_api_health"  # fastest, parameter-less tool - isolates protocol overhead

CONDITIONS = [
    "http_direct",
    "mcp_stdio_with_listtools",
    "mcp_stdio_without_listtools",
    "mcp_http_with_listtools",
    "mcp_http_without_listtools",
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


class SharedServers:
    """core_api_mock + mcp_server (streamable-http) - started once, stay up
    for the whole script. stdio spawns its own mcp_server subprocess
    per-connection separately (that's inherent to what stdio is)."""

    def __enter__(self) -> "SharedServers":
        if _port_open(CORE_API_PORT) or _port_open(MCP_HTTP_PORT):
            raise RuntimeError(f"port {CORE_API_PORT} or {MCP_HTTP_PORT} already in use")
        self._core = subprocess.Popen(
            [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
             "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
            cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(MCP_HTTP_PORT)}
        self._mcp = subprocess.Popen(
            [str(VENV_PYTHON), "src/mcp_server/main.py"],
            cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        )
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(MCP_HTTP_PORT)
        return self

    def __exit__(self, *exc) -> None:
        for proc in (self._mcp, self._core):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


async def _time_call(coro) -> float:
    start = time.perf_counter()
    await coro
    return (time.perf_counter() - start) * 1000.0


async def run_condition(condition: str, repetition: int) -> tuple[float, list[float]]:
    """Returns (setup_time_ms, [measured latencies in ms])."""
    if condition == "http_direct":
        setup_start = time.perf_counter()
        async with httpx.AsyncClient() as client:
            await client.get(CORE_API_URL)  # first request completes the TCP handshake
            setup_time = (time.perf_counter() - setup_start) * 1000.0
            for _ in range(N_WARMUP):
                await client.get(CORE_API_URL)
            latencies = [await _time_call(client.get(CORE_API_URL)) for _ in range(N_MEASURED)]
        return setup_time, latencies

    if condition.startswith("mcp_stdio"):
        with_list_tools = "without" not in condition
        setup_start = time.perf_counter()
        async with McpClient.stdio([str(VENV_PYTHON), "src/mcp_server/main.py"]) as client:
            setup_time = (time.perf_counter() - setup_start) * 1000.0
            for _ in range(N_WARMUP):
                if with_list_tools:
                    await client.call_tool(TOOL_NAME)
                else:
                    await client._session.call_tool(TOOL_NAME, arguments=None)
            latencies = []
            for _ in range(N_MEASURED):
                if with_list_tools:
                    latencies.append(await _time_call(client.call_tool(TOOL_NAME)))
                else:
                    latencies.append(await _time_call(client._session.call_tool(TOOL_NAME, arguments=None)))
        return setup_time, latencies

    if condition.startswith("mcp_http"):
        with_list_tools = "without" not in condition
        setup_start = time.perf_counter()
        async with McpClient.http(MCP_SERVER_URL) as client:
            setup_time = (time.perf_counter() - setup_start) * 1000.0
            for _ in range(N_WARMUP):
                if with_list_tools:
                    await client.call_tool(TOOL_NAME)
                else:
                    await client._session.call_tool(TOOL_NAME, arguments=None)
            latencies = []
            for _ in range(N_MEASURED):
                if with_list_tools:
                    latencies.append(await _time_call(client.call_tool(TOOL_NAME)))
                else:
                    latencies.append(await _time_call(client._session.call_tool(TOOL_NAME, arguments=None)))
        return setup_time, latencies

    raise ValueError(condition)


async def main_async(latency_writer, setup_writer) -> None:
    random.seed(42)  # reproducible condition-order shuffling, stated explicitly
    for repetition in range(1, N_REPETITIONS + 1):
        order = CONDITIONS[:]
        random.shuffle(order)
        print(f"repetition {repetition}: condition order = {order}")
        for condition in order:
            setup_time, latencies = await run_condition(condition, repetition)
            setup_writer.writerow({"repetition": repetition, "condition": condition, "setup_time_ms": f"{setup_time:.4f}"})
            for i, lat in enumerate(latencies):
                latency_writer.writerow({"repetition": repetition, "condition": condition, "call_index": i, "latency_ms": f"{lat:.4f}"})
            print(
                f"  {condition}: setup={setup_time:.2f}ms  "
                f"median={statistics.median(latencies):.3f}ms  "
                f"p95={sorted(latencies)[int(0.95 * len(latencies))]:.3f}ms  "
                f"stdev={statistics.stdev(latencies):.3f}ms"
            )


def main() -> None:
    results_dir = Path(__file__).resolve().parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    latency_path = results_dir / "e3_latencies.csv"
    setup_path = results_dir / "e3_connection_setup.csv"

    with SharedServers():
        with latency_path.open("w", newline="", encoding="utf-8") as lf, \
             setup_path.open("w", newline="", encoding="utf-8") as sf:
            latency_writer = csv.DictWriter(lf, fieldnames=["repetition", "condition", "call_index", "latency_ms"])
            latency_writer.writeheader()
            setup_writer = csv.DictWriter(sf, fieldnames=["repetition", "condition", "setup_time_ms"])
            setup_writer.writeheader()
            asyncio.run(main_async(latency_writer, setup_writer))

    print(f"wrote {latency_path}")
    print(f"wrote {setup_path}")


if __name__ == "__main__":
    main()
