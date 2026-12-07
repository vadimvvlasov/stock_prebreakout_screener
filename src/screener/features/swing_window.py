"""Swing points of one ticker that fall inside a base window (takes over #139).

Input is the ``SwingPoints`` of a whole panel (#29), one ticker row, the window
``start_idx`` and the decision week index ``t``. A point is kept when

* it belongs to the ticker row,
* it is known at the decision week: ``confirm_idx <= t`` (no look-ahead), and
* its extreme lies inside the window: ``start_idx <= extreme_idx <= t``.

Highs and lows are returned separately, each in chronological order of
``extreme_idx``, as price and week-index arrays ready for ``find_resistance``
(#32), ``check_rising_lows`` (#34) and ``pullback_depth_contraction`` (#40).
No point in the window gives empty arrays, not an exception. Nothing is
filled or invented.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.features.swing_points import (
    KIND_HIGH,
    KIND_LOW,
    FloatArray,
    IntArray,
    SwingPoints,
)


@dataclass(frozen=True)
class WindowSwings:
    """Swing highs and lows of one ticker inside one window, chronological."""

    high_prices: FloatArray
    high_idx: IntArray
    low_prices: FloatArray
    low_idx: IntArray


def swings_in_window(
    points: SwingPoints, row: int, start_idx: int, decision_week: int
) -> WindowSwings:
    """Swing highs and lows of ``row`` known at and inside the window."""
    keep = (
        (points.ticker == row)
        & (points.confirm_idx <= decision_week)
        & (points.extreme_idx >= start_idx)
        & (points.extreme_idx <= decision_week)
    )
    highs = keep & (points.kind == KIND_HIGH)
    lows = keep & (points.kind == KIND_LOW)
    return WindowSwings(
        *_chronological(points, highs),
        *_chronological(points, lows),
    )


def _chronological(
    points: SwingPoints, mask: np.ndarray
) -> tuple[FloatArray, IntArray]:
    idx = points.extreme_idx[mask].astype(np.int64)
    prices = points.price[mask].astype(np.float64)
    order = np.argsort(idx, kind="stable")
    return prices[order], idx[order]
