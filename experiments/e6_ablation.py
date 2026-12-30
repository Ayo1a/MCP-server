"""
E6 - Ablation (RQ5): remove one component at a time, only in the separate
copy (../MCP-server-expcopy), test, restore (git checkout) before the
next. Covers 4 of the 5 components (the 5th, the mcp version pin, needs
its own temporary venv and is done separately - see e6_mcp_version.py).

Does not modify src/, config/, scripts/, or tests/ in this project.

Usage: venv\\Scripts\\python.exe experiments\\e6_ablation.py \\
    --copy-root ../MCP-server-expcopy --copy-venv-python ../MCP-server-expcopy/venv/Scripts/python.exe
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
ORIGINAL_PROJECT_ROOT = THIS_DIR.parent
sys.path.insert(0, str(ORIGINAL_PROJECT_ROOT / "src"))

import httpx  # noqa: E402
from mcp_sdk.client import McpClient  # noqa: E402

CORE_API_PORT = 8000
MCP_PORT = 9401
SUBSCRIBER_KEY = "demo-subscriber-key-001"
FREE_KEY = "demo-free-key-001"
SUBSCRIBER_ARTICLE_ID = "art-003"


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


class Servers:
    def __init__(self, root: Path, venv_python: Path):
        self.root = root
        self.venv_python = venv_python
        self.url = f"http://127.0.0.1:{MCP_PORT}/mcp"

    def __enter__(self) -> "Servers":
        if _port_open(CORE_API_PORT) or _port_open(MCP_PORT):
            raise RuntimeError("port already in use")
        self._core = subprocess.Popen(
            [str(self.venv_python), "-m", "uvicorn", "src.core_api_mock.main:app",
             "--app-dir", str(self.root), "--port", str(CORE_API_PORT)],
            cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        env = {**os.environ, "MCP_TRANSPORT": "streamable-http", "MCP_PORT": str(MCP_PORT)}
        self._mcp = subprocess.Popen(
            [str(self.venv_python), "src/mcp_server/main.py"],
            cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
        )
        _wait_for_port(CORE_API_PORT)
        _wait_for_port(MCP_PORT)
        return self

    def __exit__(self, *exc) -> None:
        for proc in (self._mcp, self._core):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def restore(root: Path, *paths: str) -> None:
    subprocess.run(["git", "-C", str(root), "checkout", "--", *paths], check=True)
    status = git(root, "status", "--short", *paths)
    if status.strip():
        raise RuntimeError(f"restore failed, git status still shows changes: {status}")


# ---------------------------------------------------------------- ablation 1
def ablate_allowed_hosts(root: Path) -> None:
    path = root / "src" / "mcp_server" / "main.py"
    text = path.read_text(encoding="utf-8")
    needle = 'allowed_hosts=[f"127.0.0.1:{_port}", f"localhost:{_port}", f"host.docker.internal:{_port}"],'
    replacement = 'allowed_hosts=[f"127.0.0.1:{_port}", f"localhost:{_port}"],  # E6 ABLATION: host.docker.internal removed'
    assert needle in text, "allowed_hosts line not found - source may have changed"
    path.write_text(text.replace(needle, replacement), encoding="utf-8")


def test_allowed_hosts(servers: Servers) -> dict:
    resp = httpx.post(
        servers.url,
        headers={
            "Host": f"host.docker.internal:{MCP_PORT}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e6", "version": "0"}}},
        timeout=10,
    )
    return {"status_code": resp.status_code, "broke_as_expected": resp.status_code == 421}


# ---------------------------------------------------------------- ablation 2
def ablate_access_control(root: Path) -> None:
    path = root / "src" / "core_api_mock" / "main.py"
    text = path.read_text(encoding="utf-8")
    needle = (
        '    if api_key == SUBSCRIBER_KEY:\n'
        '        return "subscriber"\n'
        '    return "free"'
    )
    replacement = '    return "subscriber"  # E6 ABLATION: access control removed'
    assert needle in text, "_resolve_tier body not found - source may have changed"
    path.write_text(text.replace(needle, replacement), encoding="utf-8")


async def _get_article(url: str, api_key: str | None, article_id: str) -> str:
    async with McpClient.http(url, api_key=api_key) as client:
        return await client.call_tool("get_article", id=article_id)


def test_access_control(servers: Servers) -> dict:
    result = asyncio.run(_get_article(servers.url, FREE_KEY, SUBSCRIBER_ARTICLE_ID))
    leaked = "LEAK-MARKER" in result
    return {"leaked_with_free_key": leaked, "broke_as_expected": leaked}


# ---------------------------------------------------------------- ablation 3
def ablate_path_validation(root: Path) -> None:
    path = root / "src" / "mcp_server" / "main.py"
    text = path.read_text(encoding="utf-8")
    needle = (
        '        value = str(remaining.pop(name))\n'
        '        if value in _INVALID_PATH_VALUES or "/" in value or "\\\\" in value:\n'
        '            raise ValueError(f"Invalid value for parameter {name!r}: {value!r}")\n'
        '        return quote(value, safe="")'
    )
    replacement = (
        '        value = str(remaining.pop(name))\n'
        '        # E6 ABLATION: path-value validation removed\n'
        '        return quote(value, safe="")'
    )
    assert needle in text, "build_url validation not found - source may have changed"
    path.write_text(text.replace(needle, replacement), encoding="utf-8")


def test_path_validation(servers: Servers) -> dict:
    result = asyncio.run(_get_article(servers.url, FREE_KEY, ".."))
    # Historical finding (docs/research/findings.md #3): ".." used to reach
    # /api/v1/ instead of being rejected. "Invalid input" no longer appearing
    # means the rejection is gone - whatever happens instead is recorded.
    rejected = "Invalid input" in result
    return {"result_snippet": result[:200].replace("\n", " | "), "broke_as_expected": not rejected}


# ---------------------------------------------------------------- ablation 4
def ablate_shared_http_client(root: Path) -> None:
    path = root / "src" / "mcp_server" / "main.py"
    text = path.read_text(encoding="utf-8")
    old_tool_fn = (
        '    async def tool_fn(ctx: Context, **kwargs: object) -> str:\n'
        '        api_key = _resolve_key(ctx)\n'
        '        try:\n'
        '            url = build_url(endpoint_url, {name: kwargs.get(name) for name in param_names})\n'
        '        except ValueError as e:\n'
        '            return f"Invalid input: {e}"\n'
        '        client = ctx.request_context.lifespan_context.http_client\n'
        '        return await call_endpoint(url, api_key, client)'
    )
    new_tool_fn = (
        '    async def tool_fn(ctx: Context, **kwargs: object) -> str:\n'
        '        api_key = _resolve_key(ctx)\n'
        '        try:\n'
        '            url = build_url(endpoint_url, {name: kwargs.get(name) for name in param_names})\n'
        '        except ValueError as e:\n'
        '            return f"Invalid input: {e}"\n'
        '        async with httpx.AsyncClient() as client:  # E6 ABLATION: new client per call\n'
        '            return await call_endpoint(url, api_key, client)'
    )
    assert old_tool_fn in text, "tool_fn body not found - source may have changed"
    path.write_text(text.replace(old_tool_fn, new_tool_fn), encoding="utf-8")


async def _many_parallel_calls(url: str, n: int = 40) -> list[str]:
    async def one(api_key: str) -> str:
        async with McpClient.http(url, api_key=api_key) as client:
            return await client.call_tool("get_article", id=SUBSCRIBER_ARTICLE_ID)
    tasks = [one(FREE_KEY if i % 2 == 0 else SUBSCRIBER_KEY) for i in range(n)]
    results = []
    for coro in asyncio.as_completed(tasks):
        try:
            results.append(await coro)
        except Exception as e:  # noqa: BLE001
            results.append(f"EXCEPTION: {type(e).__name__}: {e}")
    return results


def test_shared_http_client(servers: Servers) -> dict:
    results = asyncio.run(_many_parallel_calls(servers.url, n=40))
    n_errors = sum(1 for r in results if r.startswith("EXCEPTION") or "Error communicating" in r)
    return {"n_calls": len(results), "n_errors": n_errors, "broke_as_expected": n_errors > 0}


ABLATIONS = [
    ("allowed_hosts_host_docker_internal", ablate_allowed_hosts, test_allowed_hosts, ["src/mcp_server/main.py"]),
    ("access_control", ablate_access_control, test_access_control, ["src/core_api_mock/main.py"]),
    ("path_value_validation", ablate_path_validation, test_path_validation, ["src/mcp_server/main.py"]),
    ("shared_http_client", ablate_shared_http_client, test_shared_http_client, ["src/mcp_server/main.py"]),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy-root", required=True)
    parser.add_argument("--copy-venv-python", required=True)
    parser.add_argument("--out", default="experiments/results/e6_ablation.csv")
    args = parser.parse_args()

    root = Path(args.copy_root).resolve()
    venv_python = Path(args.copy_venv_python).resolve()

    status = git(root, "status", "--short")
    if status.strip():
        print(f"WARNING: copy is not clean before starting:\n{status}")

    rows = []
    for name, ablate_fn, test_fn, paths in ABLATIONS:
        print(f"=== {name} ===")
        ablate_fn(root)
        diff = git(root, "diff", "--", *paths)
        print(f"applied diff:\n{diff}")
        try:
            with Servers(root, venv_python) as servers:
                result = test_fn(servers)
        except Exception as e:  # noqa: BLE001
            result = {"error": f"{type(e).__name__}: {e}", "broke_as_expected": "ERROR"}
        print(f"result: {result}")
        rows.append({"component": name, **result})
        restore(root, *paths)
        print(f"restored {paths}, git status now: {git(root, 'status', '--short', *paths)!r}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    all_keys = sorted({k for row in rows for k in row})
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["component"] + [k for k in all_keys if k != "component"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out_path}")

    final_status = git(root, "status", "--short")
    print(f"final copy git status (should be empty): {final_status!r}")


if __name__ == "__main__":
    main()
