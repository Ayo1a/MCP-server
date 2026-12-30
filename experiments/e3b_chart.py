"""
E3b chart. Must be run with the EXPERIMENT COPY's venv (matplotlib lives
there only). Bar chart: median time for the three measurements in
experiments/results/e3b_client_creation.csv (100 samples each).

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e3b_chart.py
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FIGURES_DIR = Path(__file__).resolve().parent / "figures"

LABELS = {
    "client_construction_only": "httpx.AsyncClient()\nconstruction alone\n(no request)",
    "first_request_new_client": "First request on a\nbrand-new client\n(construction not included)",
    "request_on_open_client": "Request on an\nalready-open,\nreused client",
}
ORDER = list(LABELS.keys())


def main() -> None:
    by_measurement: dict[str, list[float]] = defaultdict(list)
    with (RESULTS_DIR / "e3b_client_creation.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            by_measurement[row["measurement"]].append(float(row["time_ms"]))

    medians = [statistics.median(by_measurement[m]) for m in ORDER]
    labels = [LABELS[m] for m in ORDER]

    fig, ax = plt.subplots(figsize=(8, 5.5))
    bars = ax.bar(labels, medians, color="#2b2b2b")
    ax.bar_label(bars, fmt="%.2f ms", fontsize=9, padding=2)
    ax.set_ylabel("Median time, milliseconds (100 samples each)")
    ax.set_title(
        "E3b - Is httpx.AsyncClient() construction itself slow?\n"
        "Follow-up to E3's unexpected connection-setup result", fontsize=11,
    )
    ax.tick_params(axis="x", labelsize=8.5)
    fig.tight_layout()
    out = FIGURES_DIR / "e3b_client_creation.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
