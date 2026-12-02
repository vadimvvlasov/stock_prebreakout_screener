"""Pullback depth contraction between weekly swing points (spec section 7.5).

Input: confirmed swing highs and swing lows (price and week index each),
chronological, already restricted by the caller to the base window and to
points with ``confirm_idx <= decision week`` (``SwingPoints.known_as_of``).
The function reads no bars, so it cannot look ahead.

Rule:

- A pullback is built from each swing high ``H_k``. Its low ``L_k`` is the
  lowest swing low with week index after ``H_k`` and before the next swing
  high ``H_{k+1}`` (for the last high: any later swing low). A high with no
  such low has no pullback and is skipped.
- Depth ``d_k = (H_k - L_k) / H_k`` as a fraction (same form as spec 7.2). A
  low that is not below its high (``L_k >= H_k``) gives no pullback.
- ``decreasing_share = n_decreasing / (n_pullbacks - 1)``, where
  ``n_decreasing`` counts consecutive pullback pairs with ``d_{k+1} < d_k``
  (strict). Equal depths are not decreasing and stay in the denominator.
- At least ``MIN_PULLBACKS`` pullbacks are needed, otherwise status
  ``insufficient`` and the share is None.

Score feature only: there is no ``passed`` field and no threshold on the share.

Malformed shapes (not 1-D, price and week lengths differ) raise
``ValueError``. Invalid values (non-finite or non-positive price, week indices
not strictly increasing) give status ``invalid``. Nothing is filled, dropped
or interpolated.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]

Status = Literal["ok", "insufficient", "invalid"]

MIN_PULLBACKS = 3


@dataclass(frozen=True)
class PullbackDepth:
    """Result. ``decreasing_share`` is None unless status is ``ok``.
    ``depths`` are fractions in chronological order (empty when invalid)."""

    status: Status
    depths: tuple[float, ...]
    n_pullbacks: int
    n_decreasing: int
    decreasing_share: float | None


_INVALID = PullbackDepth("invalid", (), 0, 0, None)


def _as_series(prices: ArrayLike, weeks: ArrayLike, name: str):
    p = np.asarray(prices, dtype=np.float64)
    w = np.asarray(weeks, dtype=np.float64)
    if p.ndim != 1 or w.ndim != 1:
        raise ValueError(f"{name} prices and weeks must be 1-D")
    if len(p) != len(w):
        raise ValueError(
            f"{name} length mismatch: {len(p)} prices, {len(w)} week indices"
        )
    return p, w


def _valid(prices: FloatArray, weeks: FloatArray) -> bool:
    return bool(
        np.all(np.isfinite(prices))
        and np.all(prices > 0)
        and np.all(np.isfinite(weeks))
        and np.all(np.diff(weeks) > 0)
    )


def _pullback_depths(
    high_p: FloatArray, high_w: FloatArray, low_p: FloatArray, low_w: FloatArray
) -> tuple[float, ...]:
    next_high_w = np.append(high_w[1:], np.inf)
    depths: list[float] = []
    for h_price, h_week, end in zip(high_p, high_w, next_high_w):
        between = (low_w > h_week) & (low_w < end)
        if not between.any():
            continue
        lowest = float(low_p[between].min())
        if lowest >= h_price:
            continue
        depths.append((float(h_price) - lowest) / float(h_price))
    return tuple(depths)


def pullback_depth_contraction(
    high_prices: ArrayLike,
    high_weeks: ArrayLike,
    low_prices: ArrayLike,
    low_weeks: ArrayLike,
) -> PullbackDepth:
    """Share of consecutive pullback pairs whose depth strictly shrinks."""
    high_p, high_w = _as_series(high_prices, high_weeks, "high")
    low_p, low_w = _as_series(low_prices, low_weeks, "low")
    if not (_valid(high_p, high_w) and _valid(low_p, low_w)):
        return _INVALID

    depths = _pullback_depths(high_p, high_w, low_p, low_w)
    n = len(depths)
    if n < MIN_PULLBACKS:
        return PullbackDepth("insufficient", depths, n, 0, None)
    n_decreasing = sum(1 for a, b in pairwise(depths) if b < a)
    return PullbackDepth("ok", depths, n, n_decreasing, n_decreasing / (n - 1))
