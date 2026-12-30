"""
Follow-up to e6_ablation.py's "shared_http_client" ablation: a single
n=40 trial showed 0 errors, unlike the historical finding
(docs/research/findings.md #6, ~6% failure rate under heavy load at the
time). Concurrency bugs are inherently load-dependent and not
guaranteed to reproduce every run - this script repeats the SAME
ablate -> test -> restore cycle 5 times (not cherry-picked, all 5
recorded) to get an honest picture instead of concluding from one trial.

Usage: venv\\Scripts\\python.exe experiments\\e6_ablation_repeat_shared_client.py \\
    --copy-root ../MCP-server-expcopy --copy-venv-python ../MCP-server-expcopy/venv/Scripts/python.exe
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from e6_ablation import (
    Servers, ablate_shared_http_client, test_shared_http_client, restore, git,
)

N_TRIALS = 5


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy-root", required=True)
    parser.add_argument("--copy-venv-python", required=True)
    parser.add_argument("--out", default="experiments/results/e6_shared_client_repeat.csv")
    args = parser.parse_args()

    root = Path(args.copy_root).resolve()
    venv_python = Path(args.copy_venv_python).resolve()

    rows = []
    for trial in range(1, N_TRIALS + 1):
        ablate_shared_http_client(root)
        try:
            with Servers(root, venv_python) as servers:
                result = test_shared_http_client(servers)
        except Exception as e:  # noqa: BLE001
            result = {"error": f"{type(e).__name__}: {e}", "broke_as_expected": "ERROR"}
        restore(root, "src/mcp_server/main.py")
        status = git(root, "status", "--short", "src/mcp_server/main.py")
        print(f"trial {trial}: {result}  (restored, git status: {status!r})")
        rows.append({"trial": trial, **result})

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    keys = sorted({k for row in rows for k in row})
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["trial"] + [k for k in keys if k != "trial"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out_path}")
    n_broke = sum(1 for r in rows if r.get("broke_as_expected") is True)
    print(f"summary: {n_broke}/{N_TRIALS} trials showed at least one error")


if __name__ == "__main__":
    main()
