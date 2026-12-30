"""Summarizes experiments/results/e4_scale.csv into experiments/results/e4_summary.csv (median/p95/stdev per tool count, 30 reps each)."""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def p95(values: list[float]) -> float:
    return sorted(values)[int(0.95 * (len(values) - 1))]


def main() -> None:
    by_n: dict[str, list[dict]] = defaultdict(list)
    with (RESULTS_DIR / "e4_scale.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            by_n[row["total_tools"]].append(row)

    out_rows = []
    for n in sorted(by_n, key=int):
        rows = by_n[n]
        startup = [float(r["startup_time_ms"]) for r in rows]
        list_tools = [float(r["list_tools_time_ms"]) for r in rows]
        size = int(rows[0]["tool_list_size_bytes"])
        out_rows.append({
            "total_tools": n, "n_repetitions": len(rows),
            "startup_median_ms": f"{statistics.median(startup):.2f}",
            "startup_p95_ms": f"{p95(startup):.2f}",
            "startup_stdev_ms": f"{statistics.stdev(startup):.2f}",
            "list_tools_median_ms": f"{statistics.median(list_tools):.4f}",
            "list_tools_p95_ms": f"{p95(list_tools):.4f}",
            "list_tools_stdev_ms": f"{statistics.stdev(list_tools):.4f}",
            "tool_list_size_bytes": size,
        })

    out_path = RESULTS_DIR / "e4_summary.csv"
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"wrote {out_path}")
    for row in out_rows:
        print(row)


if __name__ == "__main__":
    main()
