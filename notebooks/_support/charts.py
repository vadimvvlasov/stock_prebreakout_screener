"""Weekly chart of one screening run, shared by the notebooks."""

from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.figure import Figure

from _support.pipeline import ScreenerRun
from _support.price_chart import draw_candles, first_visible, format_price_axes
from _support.style import BASE, DOWN, FIG_PRICE, RESISTANCE, UP, finish_figure
from screener.features.swing_points import KIND_HIGH, KIND_LOW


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

    start = best.start_idx if best is not None else None
    format_price_axes(ax, weekly, first_visible(n, start), compact=compact)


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
    fig, ax = plt.subplots(figsize=FIG_PRICE)
    draw_run(ax, run)
    ax.set_ylabel("Price ($)")
    last = run.weekly.index[-1]
    ax.set_title(
        title
        or f"{run.ticker} — completed weekly bars up to the week of {last:%Y-%m-%d}"
    )
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper left")
    return finish_figure(fig, synthetic=run.synthetic)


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
    return finish_figure(fig, synthetic=any(run.synthetic for run in runs))
