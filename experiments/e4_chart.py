"""
E4 charts. Must be run with the EXPERIMENT COPY's venv (matplotlib lives
there only). Three small multiples: startup time, list_tools time, and
tool-list size, all vs. number of tools (5/10/50/100), 30 repetitions
each (median + p95 error bar for the two timing charts).

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e4_chart.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FIGURES_DIR = Path(__file__).resolve().parent / "figures"


def load() -> list[dict]:
    with (RESULTS_DIR / "e4_summary.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> None:
    rows = load()
    ns = [int(r["total_tools"]) for r in rows]

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    ax = axes[0]
    medians = [float(r["startup_median_ms"]) for r in rows]
    p95s = [float(r["startup_p95_ms"]) for r in rows]
    ax.plot(ns, medians, color="#2b2b2b", marker="o", label="Median")
    ax.plot(ns, p95s, color="#2b2b2b", marker="s", linestyle="--", label="p95")
    ax.set_xlabel("Number of tools (N)")
    ax.set_ylabel("Startup time, ms (30 reps)")
    ax.set_title("Startup time vs. N")
    ax.set_ylim(0, max(p95s) * 1.3)
    ax.legend(fontsize=8)
    ax.grid(True, linestyle=":", linewidth=0.5, color="#888888")

    ax = axes[1]
    medians = [float(r["list_tools_median_ms"]) for r in rows]
    p95s = [float(r["list_tools_p95_ms"]) for r in rows]
    ax.plot(ns, medians, color="#2b2b2b", marker="o", label="Median")
    ax.plot(ns, p95s, color="#2b2b2b", marker="s", linestyle="--", label="p95")
    ax.set_xlabel("Number of tools (N)")
    ax.set_ylabel("list_tools() time, ms (30 reps)")
    ax.set_title("list_tools() time vs. N")
    ax.set_ylim(0, max(p95s) * 1.3)
    ax.legend(fontsize=8)
    ax.grid(True, linestyle=":", linewidth=0.5, color="#888888")

    ax = axes[2]
    sizes = [int(r["tool_list_size_bytes"]) for r in rows]
    ax.plot(ns, sizes, color="#2b2b2b", marker="o")
    ax.set_xlabel("Number of tools (N)")
    ax.set_ylabel("Tool list size, bytes (JSON)")
    ax.set_title("Tool list size vs. N")
    ax.grid(True, linestyle=":", linewidth=0.5, color="#888888")

    fig.suptitle("E4 - Scale: startup time, list_tools() time, and tool-list size vs. number of tools", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    out = FIGURES_DIR / "e4_scale.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
