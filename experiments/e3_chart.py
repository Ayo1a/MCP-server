"""
E3 charts. Must be run with the EXPERIMENT COPY's venv (matplotlib lives
there only). Two figures: per-call latency (median/p95, pooled over 3
repetitions x 500 calls) and connection setup time (median over 3
repetitions), both by condition.

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e3_chart.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FIGURES_DIR = Path(__file__).resolve().parent / "figures"

LABELS = {
    "http_direct": "Direct HTTP\n(Core API)",
    "mcp_stdio_without_listtools": "MCP stdio\n(no list_tools)",
    "mcp_stdio_with_listtools": "MCP stdio\n(+ list_tools)",
    "mcp_http_without_listtools": "MCP streamable-http\n(no list_tools)",
    "mcp_http_with_listtools": "MCP streamable-http\n(+ list_tools)",
}
ORDER = list(LABELS.keys())


def load_summary() -> dict[str, dict[str, float]]:
    rows: dict[str, dict] = {}
    with (RESULTS_DIR / "e3_summary.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.setdefault(row["condition"], {})[row["scope"]] = row
    return rows


def chart_latency(rows: dict) -> None:
    medians = [float(rows[c]["pooled_3_reps"]["median_ms"]) for c in ORDER]
    p95s = [float(rows[c]["pooled_3_reps"]["p95_ms"]) for c in ORDER]
    labels = [LABELS[c] for c in ORDER]

    x = range(len(ORDER))
    width = 0.35
    fig, ax = plt.subplots(figsize=(11, 6))
    bars_med = ax.bar([i - width / 2 for i in x], medians, width, label="Median", color="#2b2b2b")
    bars_p95 = ax.bar([i + width / 2 for i in x], p95s, width, label="p95", color="#ffffff", edgecolor="#2b2b2b", hatch="///")
    ax.bar_label(bars_med, fmt="%.2f", fontsize=8, padding=2)
    ax.bar_label(bars_p95, fmt="%.2f", fontsize=8, padding=2)
    ax.set_ylabel("Per-call latency, milliseconds (pooled, 3 reps x 500 calls)")
    ax.set_xlabel("Condition (connection reused across all calls in each condition)\n'Direct HTTP' bypasses the MCP layer entirely (reference ceiling); the other 4 ARE the MCP layer (our approach)")
    ax.set_title("E3 - Per-call latency: direct HTTP vs. MCP stdio vs. MCP streamable-http", fontsize=12)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, fontsize=9)
    ax.legend()
    fig.tight_layout()
    out = FIGURES_DIR / "e3_latency_by_condition.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


def chart_setup(rows: dict) -> None:
    setups = [float(rows[c]["connection_setup_3_reps"]["median_ms"]) for c in ORDER]
    labels = [LABELS[c] for c in ORDER]
    fig, ax = plt.subplots(figsize=(9, 5.5))
    bars = ax.bar(labels, setups, color="#2b2b2b")
    ax.bar_label(bars, fmt="%.1f", fontsize=9, padding=2)
    ax.set_ylabel("Connection setup time, milliseconds (median of 3)")
    ax.set_title("E3 - Connection setup time by condition\n(measured once per repetition, separate from per-call latency)", fontsize=11)
    ax.tick_params(axis="x", labelsize=9)
    fig.tight_layout()
    out = FIGURES_DIR / "e3_connection_setup.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


def main() -> None:
    rows = load_summary()
    chart_latency(rows)
    chart_setup(rows)


if __name__ == "__main__":
    main()
