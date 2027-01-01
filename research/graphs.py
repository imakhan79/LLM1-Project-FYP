"""Charts for research results. Unmeasured values are left out, not drawn as zero."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

from matplotlib.figure import Figure

COLORS = ("#2563eb", "#7c3aed", "#db2777", "#ea580c", "#0d9488", "#64748b")


def bar_chart(
    path: Path, title: str, values: Mapping[str, Mapping[str, float | None]],
    categories: Sequence[str], ylabel: str, percent: bool = True,
) -> Path | None:
    """Draw grouped bars: one group per category and one color per series."""
    shown = [c for c in categories if any(v.get(c) is not None for v in values.values())]
    if not shown:
        return None
    figure = Figure(figsize=(max(7, 1.9 * len(shown)), 4.8), layout="constrained")
    axis = figure.subplots()
    width = 0.8 / len(values)
    for index, (series, data) in enumerate(values.items()):
        points = [(i + (index - (len(values) - 1) / 2) * width, data[c])
                  for i, c in enumerate(shown) if data.get(c) is not None]
        if not points:
            continue
        bars = axis.bar(*zip(*points), width * 0.92, label=series,
                        color=COLORS[index % len(COLORS)])
        axis.bar_label(bars, fmt="{:.0%}" if percent else "{:.1f}", fontsize=7, padding=2)
    axis.set_xticks(range(len(shown)), [c.replace("_", "\n") for c in shown])
    axis.set(title=title, ylabel=ylabel)
    if percent:
        axis.yaxis.set_major_formatter(lambda value, _: f"{value * 100:g}%")
        axis.set_ylim(0, max(1.08, axis.get_ylim()[1]))
    axis.spines[["top", "right"]].set_visible(False)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    figure.legend(loc="outside lower center", ncols=len(values), frameon=False)
    figure.savefig(path, dpi=150)
    return path


def line_chart(
    path: Path, title: str, lines: Mapping[str, Sequence[tuple[float, float]]],
    xlabel: str, ylabel: str,
) -> Path | None:
    """Draw measured points joined by lines. Needs at least two x values."""
    if len({x for points in lines.values() for x, _ in points}) < 2:
        return None
    figure = Figure(figsize=(7, 4.5), layout="constrained")
    axis = figure.subplots()
    for index, (series, points) in enumerate(lines.items()):
        axis.plot(*zip(*sorted(points)), marker="o", label=series,
                  color=COLORS[index % len(COLORS)])
    axis.set(title=title, xlabel=xlabel, ylabel=ylabel)
    axis.set_ylim(bottom=0)
    axis.yaxis.set_major_formatter(lambda value, _: f"{value * 100:g}%")
    axis.spines[["top", "right"]].set_visible(False)
    axis.grid(alpha=0.25)
    figure.legend(loc="outside lower center", ncols=len(lines), frameon=False)
    figure.savefig(path, dpi=150)
    return path
