"""
E6 chart. Must be run with the EXPERIMENT COPY's venv (matplotlib lives
there only). Horizontal bar: for each of the 5 ablated components, did
removing it break something detectable in this experiment's test
(1 = yes, 0 = no/not reproduced this run).

Usage: ..\\MCP-server-expcopy\\venv\\Scripts\\python.exe experiments\\e6_chart.py
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

FIGURES_DIR = Path(__file__).resolve().parent / "figures"

COMPONENTS = [
    ("allowed_hosts\n(host.docker.internal)", 1, "421 Invalid Host header"),
    ("access control\n(_resolve_tier)", 1, "subscriber content leaked to free key"),
    ("path-value validation\n(build_url)", 1, "'..' reached /api/v1/ (404), rejection message gone"),
    ("shared HTTP client\n(app_lifespan)", 0, "0/6 trials showed an error at n=40 this session"),
    ("mcp version pin\n(separate temp venv)", 1, "ImportError/ModuleNotFoundError at import time"),
]


def main() -> None:
    labels = [c[0] for c in COMPONENTS]
    values = [c[1] for c in COMPONENTS]
    notes = [c[2] for c in COMPONENTS]

    fig, ax = plt.subplots(figsize=(10, 5.5))
    colors = ["#2b2b2b" if v == 1 else "#ffffff" for v in values]
    edgecolors = ["#2b2b2b"] * len(values)
    hatches = ["" if v == 1 else "///" for v in values]
    y = range(len(labels))
    bars = ax.barh(list(y), values, color=colors, edgecolor=edgecolors, hatch=hatches)
    for i, (bar, note) in enumerate(zip(bars, notes)):
        ax.text(1.03, i, note, va="center", fontsize=8.5)
    ax.set_yticks(list(y))
    ax.set_yticklabels(labels, fontsize=9)
    ax.set_xlim(0, 3.2)
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Not reproduced\nthis session", "Broke as expected"])
    ax.set_xlabel("Observed outcome when the component was removed (separate copy only)")
    ax.set_title("E6 - Ablation: effect of removing one component at a time", fontsize=12)
    ax.invert_yaxis()
    fig.tight_layout()
    out = FIGURES_DIR / "e6_ablation.png"
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
