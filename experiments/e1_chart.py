"""
E1 charts. Must be run with the EXPERIMENT COPY's venv (matplotlib lives
there only). Two figures:
  1. Measured: lines changed and whether Python was touched, for the one
     real "add a tool" step, config-driven vs. hand-written.
  2. Calculated/projected: total lines changed to add N tools, linearly
     extrapolated from the single measured data point (N=1) - explicitly
     labeled as a projection, not additional measurements.

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e1_chart.py
"""

from __future__ import annotations

import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FIGURES_DIR = Path(__file__).resolve().parent / "figures"


def load_measured() -> dict[str, dict]:
    rows = {}
    with (RESULTS_DIR / "e1_integration_effort.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["step"] == "add_tool_measured_step":
                rows[row["variant"]] = row
    return rows


def chart_measured(rows: dict[str, dict]) -> None:
    labels = ["Config-driven\n(our approach)", "Hand-written\n(baseline)"]
    lines = [int(rows["config_driven"]["lines_changed"]), int(rows["hand_written"]["lines_changed"])]
    python_touched = [rows["config_driven"]["python_code_touched"] == "True", rows["hand_written"]["python_code_touched"] == "True"]

    fig, ax = plt.subplots(figsize=(6, 5))
    colors = ["#2b2b2b", "#ffffff"]
    edgecolors = ["#2b2b2b", "#2b2b2b"]
    hatches = ["", "///"]
    bars = ax.bar(labels, lines, color=colors, edgecolor=edgecolors, hatch=hatches)
    for bar, touched in zip(bars, python_touched):
        ax.text(
            bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.3,
            f"{bar.get_height():.0f} lines\nPython touched: {touched}",
            ha="center", va="bottom", fontsize=9,
        )
    ax.set_ylabel("Lines changed (git diff --stat), measured")
    ax.set_title("E1 - Integration effort: adding ONE new tool\n(1 file changed in both cases)", fontsize=11)
    ax.set_ylim(0, max(lines) * 1.5)
    fig.tight_layout()
    out = FIGURES_DIR / "e1_lines_changed_measured.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


def chart_projected(rows: dict[str, dict]) -> None:
    config_slope = int(rows["config_driven"]["lines_changed"])
    handwritten_slope = int(rows["hand_written"]["lines_changed"])
    n_values = list(range(0, 21))
    config_values = [n * config_slope for n in n_values]
    handwritten_values = [n * handwritten_slope for n in n_values]

    fig, ax = plt.subplots(figsize=(8, 5.5))
    ax.plot(n_values, config_values, color="#2b2b2b", linestyle="-", marker="o", markersize=3, label="Config-driven (our approach) - calculated, slope = 5 lines/tool")
    ax.plot(n_values, handwritten_values, color="#2b2b2b", linestyle="--", marker="s", markersize=3, label="Hand-written (baseline) - calculated, slope = 12 lines/tool")
    ax.set_xlabel("Number of tools added (N)")
    ax.set_ylabel("Projected total lines changed (calculated)")
    ax.set_title(
        "E1 - Projected integration effort vs. number of tools\n"
        "CALCULATED from ONE measured point (N=1), not independently measured for N>1",
        fontsize=10.5,
    )
    ax.legend(fontsize=9)
    ax.grid(True, linestyle=":", linewidth=0.5, color="#888888")
    fig.tight_layout()
    out = FIGURES_DIR / "e1_projected_lines_vs_n_tools.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


def main() -> None:
    rows = load_measured()
    chart_measured(rows)
    chart_projected(rows)


if __name__ == "__main__":
    main()
