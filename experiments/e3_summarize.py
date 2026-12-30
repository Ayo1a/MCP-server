"""
Summarizes experiments/results/e3_latencies.csv and e3_connection_setup.csv
into a per-condition table (median, p95, stdev - per repetition and pooled
across all 3) and writes experiments/results/e3_summary.csv. Pure stdlib
(statistics module) - no numpy needed. Run with either venv.
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def p95(values: list[float]) -> float:
    return sorted(values)[int(0.95 * (len(values) - 1))]


def main() -> None:
    by_condition_rep: dict[tuple[str, int], list[float]] = defaultdict(list)
    by_condition_all: dict[str, list[float]] = defaultdict(list)
    with (RESULTS_DIR / "e3_latencies.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            lat = float(row["latency_ms"])
            by_condition_rep[(row["condition"], int(row["repetition"]))].append(lat)
            by_condition_all[row["condition"]].append(lat)

    setup_by_condition: dict[str, list[float]] = defaultdict(list)
    with (RESULTS_DIR / "e3_connection_setup.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            setup_by_condition[row["condition"]].append(float(row["setup_time_ms"]))

    out_rows = []
    conditions = sorted({c for c, _ in by_condition_rep})
    for condition in conditions:
        for rep in (1, 2, 3):
            values = by_condition_rep[(condition, rep)]
            out_rows.append({
                "condition": condition, "scope": f"repetition_{rep}", "n": len(values),
                "median_ms": f"{statistics.median(values):.4f}",
                "p95_ms": f"{p95(values):.4f}",
                "stdev_ms": f"{statistics.stdev(values):.4f}",
            })
        pooled = by_condition_all[condition]
        out_rows.append({
            "condition": condition, "scope": "pooled_3_reps", "n": len(pooled),
            "median_ms": f"{statistics.median(pooled):.4f}",
            "p95_ms": f"{p95(pooled):.4f}",
            "stdev_ms": f"{statistics.stdev(pooled):.4f}",
        })
        setups = setup_by_condition[condition]
        out_rows.append({
            "condition": condition, "scope": "connection_setup_3_reps", "n": len(setups),
            "median_ms": f"{statistics.median(setups):.4f}",
            "p95_ms": f"{p95(setups):.4f}",
            "stdev_ms": f"{statistics.stdev(setups):.4f}" if len(setups) > 1 else "n/a",
        })

    out_path = RESULTS_DIR / "e3_summary.csv"
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["condition", "scope", "n", "median_ms", "p95_ms", "stdev_ms"])
        writer.writeheader()
        writer.writerows(out_rows)
    print(f"wrote {out_path}")
    for row in out_rows:
        if row["scope"] in ("pooled_3_reps", "connection_setup_3_reps"):
            print(row)


if __name__ == "__main__":
    main()
