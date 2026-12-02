"""Prior impulse detector over (tickers, weeks) arrays.

Definitions (spec section 6, open question Q7, ADR-004):

For a base starting at week ``b`` the window ends at ``e = b - 1``, the last
completed week before the base. The base start week is never inside the
window. Candidate windows have start ``s = e - L + 1`` for each length ``L`` in
``min_weeks..max_weeks``. A window qualifies only if all hold:

a. ``s >= 0``.
b. Every High, Low and Close in ``s..e`` is finite and positive, and
   ``High >= Low``. Otherwise the window is invalid and does not qualify.
c. ``trend_ok(close)[e]`` is True (price above a rising 30-week MA).
d. Using only ``detect_swing_points(...).known_as_of(e)`` and points with
   ``extreme_idx >= s``: at least 2 swing highs, each strictly greater than
   the previous one in time order.
e. The same rule for swing lows (strictly rising, at least 2).

Selection: among qualifying windows the longest one wins (ADR-004). Lengths
are unique per base start, so no tie remains. A tie on swing prices means
"not rising". No minimum percentage gain is applied.

Because only swing points with ``confirm_idx <= e`` count, the last two weeks
of the window never contribute a swing point, and nothing at weeks ``>= b`` is
read: the result does not depend on later data. NaN is never filled. Weekly
arrays are the caller's responsibility (incomplete weeks already NaN). Indices
are weekly array positions, not dates. Rows (tickers) are independent.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from screener.features.swing_points import (
    KIND_HIGH,
    KIND_LOW,
    SwingPoints,
    detect_swing_points,
)
from screener.features.trend_ma import trend_ok

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]

DEFAULT_MIN_WEEKS = 13
DEFAULT_MAX_WEEKS = 26
NOT_QUALIFIED = -1
MIN_SWING_POINTS = 2


@dataclass(frozen=True)
class PriorImpulse:
    """Chosen impulse window per ticker as parallel arrays.

    Not qualified: ``qualified`` False, ``start_idx``, ``end_idx`` and
    ``length`` are -1, swing counts 0 and swing prices NaN.
    ``base_start`` echoes the input.
    """

    qualified: BoolArray
    start_idx: IntArray
    end_idx: IntArray
    length: IntArray
    n_swing_highs: IntArray
    n_swing_lows: IntArray
    first_swing_high: FloatArray
    last_swing_high: FloatArray
    first_swing_low: FloatArray
    last_swing_low: FloatArray
    base_start: IntArray


def _validate(
    high: FloatArray,
    low: FloatArray,
    close: FloatArray,
    base_start: NDArray[np.generic],
    min_weeks: int,
    max_weeks: int,
) -> None:
    for name, arr in (("high", high), ("low", low), ("close", close)):
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, weeks), got {arr.ndim}-D")
    if not high.shape == low.shape == close.shape:
        raise ValueError(
            f"shape mismatch: high {high.shape}, low {low.shape}, close {close.shape}"
        )
    n_tickers, n_weeks = high.shape
    if base_start.shape != (n_tickers,):
        raise ValueError(
            f"base_start must have shape ({n_tickers},), got {base_start.shape}"
        )
    if not np.issubdtype(base_start.dtype, np.integer):
        raise ValueError(f"base_start must be an integer array, got {base_start.dtype}")
    if base_start.size and (base_start.min() < 0 or base_start.max() > n_weeks):
        raise ValueError(f"base_start values must be in [0, {n_weeks}]")
    if min_weeks < 1:
        raise ValueError(f"min_weeks must be >= 1, got {min_weeks}")
    if max_weeks < min_weeks:
        raise ValueError(f"max_weeks must be >= min_weeks, got {max_weeks}")


def _window_valid(
    high: FloatArray, low: FloatArray, close: FloatArray, s: int, e: int
) -> bool:
    """Condition (b): finite, positive prices and High >= Low over ``s..e``."""
    h, lo, c = high[s : e + 1], low[s : e + 1], close[s : e + 1]
    finite = np.isfinite(h).all() and np.isfinite(lo).all() and np.isfinite(c).all()
    if not finite:
        return False
    return bool((h > 0).all() and (lo > 0).all() and (c > 0).all() and (h >= lo).all())


def _rising_prices(
    points: SwingPoints, kind: int, start: int
) -> FloatArray | None:
    """Prices of swing points of ``kind`` from ``start`` on, if strictly rising."""
    keep = (points.kind == kind) & (points.extreme_idx >= start)
    prices = points.price[keep]  # already in time order
    if prices.size < MIN_SWING_POINTS or not bool((np.diff(prices) > 0).all()):
        return None
    return prices


def _longest_window(
    high: FloatArray,
    low: FloatArray,
    close: FloatArray,
    points: SwingPoints,
    e: int,
    min_weeks: int,
    max_weeks: int,
) -> tuple[int, FloatArray, FloatArray] | None:
    """Longest qualifying length with its swing high / low prices, or None."""
    for length in range(max_weeks, min_weeks - 1, -1):
        s = e - length + 1
        if s < 0:
            continue
        if not _window_valid(high, low, close, s, e):
            continue
        highs = _rising_prices(points, KIND_HIGH, s)
        lows = _rising_prices(points, KIND_LOW, s)
        if highs is not None and lows is not None:
            return length, highs, lows
    return None


def detect_prior_impulse(
    high: FloatArray,
    low: FloatArray,
    close: FloatArray,
    base_start: IntArray,
    *,
    min_weeks: int = DEFAULT_MIN_WEEKS,
    max_weeks: int = DEFAULT_MAX_WEEKS,
) -> PriorImpulse:
    """Choose the longest qualifying impulse window before each base start."""
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    base_start = np.asarray(base_start)
    _validate(high, low, close, base_start, min_weeks, max_weeks)

    n_tickers = high.shape[0]
    qualified = np.zeros(n_tickers, dtype=bool)
    start_idx = np.full(n_tickers, NOT_QUALIFIED, dtype=np.int64)
    end_idx = np.full(n_tickers, NOT_QUALIFIED, dtype=np.int64)
    length = np.full(n_tickers, NOT_QUALIFIED, dtype=np.int64)
    n_highs = np.zeros(n_tickers, dtype=np.int64)
    n_lows = np.zeros(n_tickers, dtype=np.int64)
    first_high = np.full(n_tickers, np.nan)
    last_high = np.full(n_tickers, np.nan)
    first_low = np.full(n_tickers, np.nan)
    last_low = np.full(n_tickers, np.nan)

    swings = detect_swing_points(high, low)
    trend = trend_ok(close)

    for row in range(n_tickers):
        e = int(base_start[row]) - 1
        if e < min_weeks - 1:
            continue
        # e < n_weeks because base_start <= n_weeks.
        if not trend[row, e]:
            continue
        mine = swings.known_as_of(e)
        mine = _row_points(mine, row)
        found = _longest_window(
            high[row], low[row], close[row], mine, e, min_weeks, max_weeks
        )
        if found is None:
            continue
        window, highs, lows = found
        qualified[row] = True
        start_idx[row] = e - window + 1
        end_idx[row] = e
        length[row] = window
        n_highs[row], n_lows[row] = highs.size, lows.size
        first_high[row], last_high[row] = highs[0], highs[-1]
        first_low[row], last_low[row] = lows[0], lows[-1]

    return PriorImpulse(
        qualified=qualified,
        start_idx=start_idx,
        end_idx=end_idx,
        length=length,
        n_swing_highs=n_highs,
        n_swing_lows=n_lows,
        first_swing_high=first_high,
        last_swing_high=last_high,
        first_swing_low=first_low,
        last_swing_low=last_low,
        base_start=base_start.astype(np.int64),
    )


def _row_points(points: SwingPoints, row: int) -> SwingPoints:
    """Swing points of one ticker (order by extreme_idx is preserved)."""
    keep = points.ticker == row
    return SwingPoints(
        ticker=points.ticker[keep],
        extreme_idx=points.extreme_idx[keep],
        confirm_idx=points.confirm_idx[keep],
        kind=points.kind[keep],
        price=points.price[keep],
        n_weeks=points.n_weeks,
    )
