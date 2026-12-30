"""
Captures the machine/software environment for one experiment run: date,
CPU, RAM, Windows version, Python version, relevant package versions, and
the current git commit of the project this script lives in. Every
experiment script calls this and writes its output alongside its results,
so each CSV/chart in experiments/results and experiments/figures can be
traced back to exactly what produced it (per the thesis's reproducibility
requirement - this file itself changes nothing in src/config/scripts/tests,
it only reads and reports).

Usage: venv\\Scripts\\python.exe experiments\\env_info.py [--note "free text"]
Prints a human-readable block to stdout; also importable as capture() for
scripts that want the same dict to embed in their own CSV/metadata.
"""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

_TRACKED_PACKAGES = [
    "mcp", "httpx", "fastapi", "uvicorn", "pyyaml", "keyring",
    "langchain-mcp-adapters", "langgraph", "langchain-google-genai",
    "llama-index-core", "llama-index-tools-mcp", "llama-index-llms-google-genai",
    "pytest",
]


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"<error: {e}>"


def _windows_info() -> dict[str, str]:
    ps_cmd = (
        "$os = Get-CimInstance Win32_OperatingSystem; "
        "$cpu = Get-CimInstance Win32_Processor; "
        "Write-Output \"$($os.Caption)|$($os.Version)|$($os.BuildNumber)|"
        "$($cpu.Name)|$($cpu.NumberOfCores)|$($cpu.NumberOfLogicalProcessors)|"
        "$([math]::Round($os.TotalVisibleMemorySize/1MB,2))|"
        "$([math]::Round($os.FreePhysicalMemory/1MB,2))\""
    )
    out = _run(["powershell", "-NoProfile", "-Command", ps_cmd])
    parts = out.split("|")
    if len(parts) != 8:
        return {"windows_raw": out}
    keys = [
        "windows_caption", "windows_version", "windows_build",
        "cpu_name", "cpu_cores", "cpu_logical_processors",
        "ram_total_gb", "ram_free_gb",
    ]
    return dict(zip(keys, parts))


def _pip_freeze_subset() -> dict[str, str]:
    out = _run([sys.executable, "-m", "pip", "freeze"])
    versions = {}
    for line in out.splitlines():
        if "==" not in line:
            continue
        name, _, version = line.partition("==")
        if name.lower() in _TRACKED_PACKAGES:
            versions[name.lower()] = version
    return versions


def _git_info() -> dict[str, str]:
    commit = _run(["git", "-C", str(PROJECT_ROOT), "rev-parse", "HEAD"])
    branch = _run(["git", "-C", str(PROJECT_ROOT), "rev-parse", "--abbrev-ref", "HEAD"])
    dirty = _run(["git", "-C", str(PROJECT_ROOT), "status", "--short"])
    return {"git_commit": commit, "git_branch": branch, "git_dirty": bool(dirty), "git_status_short": dirty}


def capture() -> dict:
    date_str = _run(["powershell", "-NoProfile", "-Command", "Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'"])
    return {
        "date": date_str,
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        **_windows_info(),
        "packages": _pip_freeze_subset(),
        **_git_info(),
    }


def _print_block(info: dict, note: str | None) -> None:
    print("=== Environment ===")
    print(f"date: {info['date']}")
    print(f"windows: {info.get('windows_caption', '?')} (version {info.get('windows_version', '?')}, build {info.get('windows_build', '?')})")
    print(f"cpu: {info.get('cpu_name', '?')} | cores={info.get('cpu_cores', '?')} logical={info.get('cpu_logical_processors', '?')}")
    print(f"ram: total={info.get('ram_total_gb', '?')} GB, free at capture time={info.get('ram_free_gb', '?')} GB")
    print(f"python: {info['python_version']} ({info['python_executable']})")
    print(f"git commit: {info['git_commit']} (branch {info['git_branch']}, dirty={info['git_dirty']})")
    if info["git_dirty"]:
        print(f"git status --short:\n{info['git_status_short']}")
    print("packages:")
    for name, version in sorted(info["packages"].items()):
        print(f"  {name}=={version}")
    if note:
        print(f"note: {note}")
    print("===================")


if __name__ == "__main__":
    note = None
    if "--note" in sys.argv:
        note = sys.argv[sys.argv.index("--note") + 1]
    _print_block(capture(), note)
