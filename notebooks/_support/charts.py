"""Weekly chart of one screening run, shared by the notebooks."""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, NullFormatter

from _support.helpers import add_synthetic_watermark
from _support.pipeline import ScreenerRun
from screener.features.swing_points import KIND_HIGH, KIND_LOW

UP = "#1b7f5c"
DOWN = "#c2410c"
RESISTANCE = "#7c3aed"
BASE = "#2563eb"
MUTED = "#64748b"

VISIBLE_WEEKS = 104  # about two years; the base must stay readable


def draw_candles(ax, weekly) -> None:
    """Weekly candles drawn with two vectorised calls."""
    x = np.arange(len(weekly))
    o = weekly["Open"].to_numpy()
    c = weekly["Close"].to_numpy()
    up = c >= o
    colors = np.where(up, UP, DOWN)
    ax.vlines(x, weekly["Low"], weekly["High"], colors=colors, linewidth=1, zorder=2)
    ax.bar(
        x,
        np.maximum(np.abs(c - o), 1e-9),
        bottom=np.minimum(o, c),
        width=0.7,
        color=colors,
        zorder=3,
    )


def draw_run(ax, run: ScreenerRun, *, compact: bool = False) -> None:
    """Candles, chosen base window, resistance and swing points on ``ax``."""
    weekly = run.weekly
    draw_candles(ax, weekly)
    n = len(weekly)
    best = run.best
    if best is not None and run.swings is not None:
        ax.axvspan(
            best.start_idx - 0.5,
            n - 0.5,
            color=BASE,
            alpha=0.07,
            label=f"Base window ({best.weeks} weeks)",
        )
        for level, name in (
            (best.highest_high, "Base high"),
            (best.lowest_low, "Base low"),
        ):
            ax.axhline(level, color=BASE, linestyle="--", linewidth=1, label=name)
        if best.resistance.level is not None:
            ax.axhline(
                best.resistance.level,
                color=RESISTANCE,
                linewidth=2,
                label=f"Resistance {best.resistance.level:,.2f} "
                f"({best.resistance.touches} touches)",
            )
        if not compact:
            _draw_swings(ax, run, best.start_idx)

    first = _first_visible(n, best)
    _format_axes(ax, weekly, first, compact=compact)


def _first_visible(n: int, best) -> int:
    """First plotted week: two years back, or earlier if the base is longer."""
    first = n - VISIBLE_WEEKS
    if best is not None:
        first = min(first, best.start_idx - 8)
    return max(0, first)


def _format_axes(ax, weekly, first: int, *, compact: bool) -> None:
    n = len(weekly)
    shown = weekly.iloc[first:]
    low, high = float(shown["Low"].min()), float(shown["High"].max())
    ax.set_yscale("log")
    ax.set_ylim(low * 0.95, high * 1.05)
    ax.set_xlim(first - 1, n)
    count = 3 if compact else 10
    ticks = np.linspace(first, n - 1, count).astype(int)
    ax.set_xticks(ticks)
    ax.set_xticklabels(
        [weekly.index[i].strftime("%b %y") for i in ticks],
        fontsize=7 if compact else 10,
    )
    ax.set_yticks(np.geomspace(low, high, 3 if compact else 7))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.yaxis.set_minor_formatter(NullFormatter())
    ax.grid(True, alpha=0.25)
    ax.tick_params(axis="y", labelsize=7 if compact else 10)


def _draw_swings(ax, run: ScreenerRun, start_idx: int) -> None:
    sw = run.swings
    for kind, marker, color, label in (
        (KIND_HIGH, "v", DOWN, "Swing high"),
        (KIND_LOW, "^", UP, "Swing low"),
    ):
        mask = (sw.ticker == 0) & (sw.kind == kind) & (sw.extreme_idx >= start_idx)
        ax.scatter(
            sw.extreme_idx[mask],
            sw.price[mask],
            marker=marker,
            s=70,
            color=color,
            edgecolor="white",
            zorder=5,
            label=label,
        )


def weekly_chart(run: ScreenerRun, title: str | None = None) -> Figure:
    """Full-size chart of one run."""
    fig, ax = plt.subplots(figsize=(14, 7))
    draw_run(ax, run)
    ax.set_ylabel("Price ($)")
    ax.set_title(title or f"{run.ticker} — weekly bars (completed weeks)")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper left")
    fig.tight_layout()
    if run.synthetic:
        add_synthetic_watermark(fig)
    return fig


def small_multiples(runs: list[ScreenerRun], columns: int = 3) -> Figure:
    """One compact panel per ticker, titled with its candidate state."""
    rows = max(1, -(-len(runs) // columns))
    fig, axes = plt.subplots(
        rows, columns, figsize=(5 * columns, 3.4 * rows), squeeze=False
    )
    flat = axes.flatten()
    for ax, run in zip(flat, runs, strict=False):
        if run.weekly.empty:
            ax.text(0.5, 0.5, f"{run.ticker}\nno data", ha="center", va="center")
            ax.set_xticks([])
            ax.set_yticks([])
            continue
        draw_run(ax, run, compact=True)
        mark = " (synthetic)" if run.synthetic else ""
        ax.set_title(f"{run.ticker}{mark}: {run.state_label}", fontsize=9)
    for ax in flat[len(runs) :]:
        ax.axis("off")
    fig.tight_layout()
    if any(run.synthetic for run in runs):
        add_synthetic_watermark(fig)
    return fig
