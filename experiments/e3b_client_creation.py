"""
Small follow-up to E3's unexpected result (direct HTTP's own connection
setup was ~315ms - surprisingly high for a loopback TCP connection). Tests
one possible cause: that constructing httpx.AsyncClient() itself is slow
on this machine, independent of the network request that follows it.

Three measurements, all in one process (so they share whatever system
state - CPU/memory pressure - is present at the time):
  1. httpx.AsyncClient() construction alone, 100 times (no request at all).
  2. The first request made on a BRAND NEW client (one new client per
     sample, 100 samples) - mirrors what E3's "connection setup" measured.
  3. A request on an ALREADY-OPEN, reused client (one client, 100 requests
     against it) - mirrors E3's steady-state per-call latency.

This does not prove what caused E3's result either way - it only checks
whether client construction alone is slow enough to plausibly be part of
it. Reported honestly regardless of which way it comes out.

Usage: venv\\Scripts\\python.exe experiments\\e3b_client_creation.py
"""

from __future__ import annotations

import asyncio
import csv
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
CORE_API_PORT = 8000
CORE_API_URL = f"http://127.0.0.1:{CORE_API_PORT}/"
N_SAMPLES = 100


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


async def measure_construction_only(n: int) -> list[float]:
    """httpx.AsyncClient() construction alone - no request, no network."""
    timings = []
    for _ in range(n):
        start = time.perf_counter()
        client = httpx.AsyncClient()
        timings.append((time.perf_counter() - start) * 1000.0)
        await client.aclose()
    return timings


async def measure_first_request_new_client(n: int) -> list[float]:
    """A brand new client's first-ever request, one new client per sample."""
    timings = []
    for _ in range(n):
        async with httpx.AsyncClient() as client:
            start = time.perf_counter()
            await client.get(CORE_API_URL)
            timings.append((time.perf_counter() - start) * 1000.0)
    return timings


async def measure_request_on_open_client(n: int) -> list[float]:
    """Requests against one already-open, already-used client."""
    timings = []
    async with httpx.AsyncClient() as client:
        await client.get(CORE_API_URL)  # warm it up first, like E3 did
        for _ in range(n):
            start = time.perf_counter()
            await client.get(CORE_API_URL)
            timings.append((time.perf_counter() - start) * 1000.0)
    return timings


async def main_async() -> dict[str, list[float]]:
    return {
        "client_construction_only": await measure_construction_only(N_SAMPLES),
        "first_request_new_client": await measure_first_request_new_client(N_SAMPLES),
        "request_on_open_client": await measure_request_on_open_client(N_SAMPLES),
    }


def main() -> None:
    if _port_open(CORE_API_PORT):
        raise RuntimeError(f"port {CORE_API_PORT} already in use")
    core_proc = subprocess.Popen(
        [str(VENV_PYTHON), "-m", "uvicorn", "src.core_api_mock.main:app",
         "--app-dir", str(PROJECT_ROOT), "--port", str(CORE_API_PORT)],
        cwd=PROJECT_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_port(CORE_API_PORT)
        results = asyncio.run(main_async())
    finally:
        core_proc.terminate()
        try:
            core_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            core_proc.kill()

    out_path = Path(__file__).resolve().parent / "results" / "e3b_client_creation.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["measurement", "sample_index", "time_ms"])
        writer.writeheader()
        for measurement, timings in results.items():
            for i, t in enumerate(timings):
                writer.writerow({"measurement": measurement, "sample_index": i, "time_ms": f"{t:.5f}"})

    import statistics
    print(f"n={N_SAMPLES} each")
    for measurement, timings in results.items():
        print(
            f"{measurement}: median={statistics.median(timings):.4f}ms "
            f"mean={statistics.mean(timings):.4f}ms "
            f"stdev={statistics.stdev(timings):.4f}ms "
            f"min={min(timings):.4f}ms max={max(timings):.4f}ms"
        )
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
