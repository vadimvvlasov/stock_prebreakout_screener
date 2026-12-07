"""Weekly candles and price axes shared by every chart in the notebooks.

The x axis is the week number (0 = first row of the weekly frame); dates are
shown only as tick labels, so gaps in trading weeks do not leave holes.
"""

from __future__ import annotations

import numpy as np
from matplotlib.ticker import FuncFormatter, NullFormatter

from _support.style import DOWN, GRID_ALPHA, UP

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


def first_visible(n: int, keep_from: int | None = None) -> int:
    """First plotted week: two years back, or earlier to keep ``keep_from``.

    ``keep_from`` is a week that must stay in view (a base or impulse
    start); eight weeks of context are kept before it.
    """
    first = n - VISIBLE_WEEKS
    if keep_from is not None:
        first = min(first, keep_from - 8)
    return max(0, first)


def format_price_axes(ax, weekly, first: int = 0, *, compact: bool = False) -> None:
    """Log price axis and date ticks for weeks ``first`` to the last week.

    The x axis is the week number (0 = first row of ``weekly``), as drawn by
    :func:`draw_candles`.
    """
    n = len(weekly)
    shown = weekly.iloc[first:]
    low, high = float(shown["Low"].min()), float(shown["High"].max())
    ax.set_xlim(first - 1, n)
    count = 3 if compact else 10
    ticks = np.linspace(first, n - 1, count).astype(int)
    ax.set_xticks(ticks)
    ax.set_xticklabels(
        [weekly.index[i].strftime("%b %y") for i in ticks],
        fontsize=7 if compact else 10,
    )
    log_price_axis(ax, low, high, ticks=3 if compact else 7)
    ax.grid(True, alpha=GRID_ALPHA)
    ax.tick_params(axis="y", labelsize=7 if compact else 10)


def log_price_axis(ax, low: float, high: float, *, ticks: int = 7) -> None:
    """Log y axis from ``low`` to ``high`` with plain price labels.

    Prices under 10 keep two decimals, so cheap stocks do not show
    repeated labels.
    """
    ax.set_yscale("log")
    ax.set_ylim(low * 0.95, high * 1.05)
    ax.set_yticks(np.geomspace(low, high, ticks))
    digits = 2 if high < 10 else 0
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.{digits}f}"))
    ax.yaxis.set_minor_formatter(NullFormatter())
