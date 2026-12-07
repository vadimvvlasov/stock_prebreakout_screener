"""Charts of screening runs, shared by the notebooks."""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from matplotlib.patches import Patch

from _support.pipeline import ScreenerRun
from _support.price_chart import draw_candles, first_visible, format_price_axes
from _support.style import (
    BASE,
    CHECK_FAILED,
    CHECK_MISSING,
    CHECK_NOT_APPLICABLE,
    CHECK_PASSED,
    CHECK_UNKNOWN,
    DOWN,
    FIG_PRICE,
    MUTED,
    RESISTANCE,
    UP,
    finish_figure,
)
from screener.domain.enums import CheckStatus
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


STATUS_STYLE = {
    CheckStatus.PASSED: (CHECK_PASSED, "✓"),
    CheckStatus.FAILED: (CHECK_FAILED, "✗"),
    CheckStatus.UNKNOWN: (CHECK_UNKNOWN, "?"),
    CheckStatus.NOT_APPLICABLE: (CHECK_NOT_APPLICABLE, "–"),
}
LIGHT_STATUSES = (CheckStatus.UNKNOWN, CheckStatus.NOT_APPLICABLE)
MAX_MARKED_DAYS = 60  # above this, cell markers no longer fit


def status_heatmap(
    matrix: pd.DataFrame, candidates: list[bool], title: str, *, synthetic: bool
) -> Figure:
    """Checks (rows) by decision day (columns), coloured and marked by status.

    ``candidates`` flags the days on which every check passed; they are
    underlined by a bar under the grid.
    """
    keys = [None, *STATUS_STYLE]
    colours = [CHECK_MISSING, *(STATUS_STYLE[k][0] for k in STATUS_STYLE)]
    codes = np.array(
        [[keys.index(v) for v in row] for row in matrix.to_numpy(dtype=object)]
    )
    n_rows, n_days = codes.shape
    fig, ax = plt.subplots(figsize=(FIG_PRICE[0], 1.2 + 0.42 * (n_rows + 1)))
    ax.imshow(
        codes,
        cmap=ListedColormap(colours),
        vmin=0,
        vmax=len(colours) - 1,
        aspect="auto",
        interpolation="nearest",
    )
    if n_days <= MAX_MARKED_DAYS:
        for (r, c), code in np.ndenumerate(codes):
            if code:
                ax.text(
                    c,
                    r,
                    STATUS_STYLE[keys[code]][1],
                    ha="center",
                    va="center",
                    fontsize=8,
                    color="black" if keys[code] in LIGHT_STATUSES else "white",
                )
    ax.bar(
        [i for i, ok in enumerate(candidates) if ok],
        0.35,
        bottom=n_rows - 0.4,
        width=1.0,
        color=BASE,
    )
    ax.set_ylim(n_rows + 0.05, -0.5)
    ax.set_yticks(
        range(n_rows + 1),
        [f"{i}. {name}" for i, name in enumerate(matrix.index, start=1)]
        + ["All passed"],
    )
    step = max(1, -(-n_days // 12))
    ticks = list(range(0, n_days, step))
    ax.set_xticks(
        ticks, [f"{matrix.columns[i]:%Y-%m-%d}" for i in ticks], rotation=30, ha="right"
    )
    ax.set_xticks(np.arange(-0.5, n_days), minor=True)
    ax.set_yticks(np.arange(-0.5, n_rows), minor=True)
    ax.grid(which="minor", color="white", linewidth=0.6)
    ax.tick_params(which="both", length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    handles = [
        Patch(
            facecolor=STATUS_STYLE[k][0],
            edgecolor=MUTED,
            label=f"{STATUS_STYLE[k][1]} {k.value.replace('_', ' ')}",
        )
        for k in STATUS_STYLE
    ] + [Patch(facecolor=BASE, label="all checks passed")]
    ax.legend(
        handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False
    )
    ax.set_title(title)
    return finish_figure(fig, synthetic=synthetic)
