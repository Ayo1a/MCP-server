"""
E2 chart: leak counts by check category, gating on vs. gating off.
Must be run with the EXPERIMENT COPY's venv (matplotlib lives there only,
per instruction) - reads CSVs from experiments/results/ in this project and
writes the PNG to experiments/figures/ in this project; it does not need
the copy's source code, only its matplotlib install.

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e2_chart.py
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS_DIR = Path(__file__).resolve().parent / "results"
FIGURES_DIR = Path(__file__).resolve().parent / "figures"

CATEGORY_LABELS = {
    "search_articles": "search_articles",
    "get_article_free_article": "get_article\n(free article)",
    "get_article_subscriber_article": "get_article\n(subscriber article)",
    "get_article_malformed_id": "malformed id",
    "get_article_extra_arg_subscriber_key": "extra arg\n(subscriber_key)",
    "get_article_50_parallel_mixed_keys": "50 parallel\n(mixed keys)",
}


def _category(row: dict) -> str:
    if row["operation"] == "get_article":
        return "get_article_" + ("subscriber_article" if row["article_id"].startswith("subscriber:") else "free_article")
    return row["operation"]


def load_counts(csv_path: Path) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    with csv_path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["observed_leak"] == "True":
                counts[_category(row)] += 1
    return counts


def main() -> None:
    on_counts = load_counts(RESULTS_DIR / "e2_gating_on.csv")
    off_counts = load_counts(RESULTS_DIR / "e2_gating_off.csv")

    categories = list(CATEGORY_LABELS.keys())
    on_values = [on_counts.get(c, 0) for c in categories]
    off_values = [off_counts.get(c, 0) for c in categories]
    labels = [CATEGORY_LABELS[c] for c in categories]

    x = range(len(categories))
    width = 0.35

    fig, ax = plt.subplots(figsize=(10, 6))
    bars_on = ax.bar(
        [i - width / 2 for i in x], on_values, width,
        label="Our approach - gating ON (unmodified project)",
        color="#2b2b2b", hatch="",
    )
    bars_off = ax.bar(
        [i + width / 2 for i in x], off_values, width,
        label="Baseline - gating OFF (experiment copy only)",
        color="#ffffff", edgecolor="#2b2b2b", hatch="///",
    )

    ax.set_ylabel("Number of leaked responses (count)")
    ax.set_xlabel("Check category")
    ax.set_title("E2 - Access control: leaked subscriber content by check category\n(110 checks per condition; see experiments/results/e2_gating_*.csv)")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, fontsize=8)
    ax.legend()
    ax.bar_label(bars_on, padding=2, fontsize=8)
    ax.bar_label(bars_off, padding=2, fontsize=8)
    ax.set_ylim(0, max(off_values + on_values + [1]) * 1.25)
    fig.tight_layout()

    out_path = FIGURES_DIR / "e2_leaks_by_category.png"
    fig.savefig(out_path, dpi=150)
    print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
