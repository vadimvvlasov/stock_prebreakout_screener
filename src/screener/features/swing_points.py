"""Five-bar weekly swing high / swing low detector over (tickers, weeks) arrays.

Definitions (spec section 5):

- Swing high at week ``i``: ``High[i]`` is strictly greater than ``High[i-2]``,
  ``High[i-1]``, ``High[i+1]`` and ``High[i+2]``.
- Swing low at week ``i``: ``Low[i]`` is strictly lower than the Low of the
  same four weeks.
- The point is confirmed at week ``i + 2``: it is only knowable once the two
  following weeks exist. ``SwingPoints.known_as_of(t)`` returns exactly the
  points with ``confirm_idx <= t``, which is the no-look-ahead guarantee.

Ties are not swing points. A NaN in the compared value or any of its four
neighbours gives no point of that kind (never filled or interpolated). Weeks
0, 1, n-2 and n-1 never produce a point. Rows (tickers) are independent.
Indices are weekly array positions, not dates. The function receives arrays
only: no resampling, no calendar logic.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]

WIDTH = 2
KIND_HIGH = 0
KIND_LOW = 1


@dataclass(frozen=True)
class SwingPoints:
    """Swing points as parallel arrays, ordered by (ticker, extreme_idx, kind).

    ``kind`` is ``KIND_HIGH`` (0) or ``KIND_LOW`` (1), so highs come before
    lows on equal index. ``n_weeks`` is the number of weeks the points were
    observed over; ``known_as_of(t)`` returns a view with ``n_weeks == t + 1``.
    """

    ticker: IntArray
    extreme_idx: IntArray
    confirm_idx: IntArray
    kind: NDArray[np.int8]
    price: FloatArray
    n_weeks: int

    def __len__(self) -> int:
        return int(self.ticker.shape[0])

    def known_as_of(self, t: int) -> SwingPoints:
        """Points with ``confirm_idx <= t``; ``ValueError`` if t not in [0, n-1]."""
        if not 0 <= t < self.n_weeks:
            raise ValueError(f"t must be in [0, {self.n_weeks - 1}], got {t}")
        keep = self.confirm_idx <= t
        return SwingPoints(
            ticker=self.ticker[keep],
            extreme_idx=self.extreme_idx[keep],
            confirm_idx=self.confirm_idx[keep],
            kind=self.kind[keep],
            price=self.price[keep],
            n_weeks=t + 1,
        )


def _validate(high: FloatArray, low: FloatArray) -> None:
    for name, arr in (("high", high), ("low", low)):
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, weeks), got {arr.ndim}-D")
    if high.shape != low.shape:
        raise ValueError(f"shape mismatch: high {high.shape}, low {low.shape}")


def _strict_extreme_mask(values: FloatArray, *, highs: bool) -> NDArray[np.bool_]:
    """Boolean mask of weeks strictly beyond all four neighbours (False on NaN)."""
    n = values.shape[1]
    mask = np.zeros(values.shape, dtype=bool)
    if n < 2 * WIDTH + 1:
        return mask
    centre = values[:, WIDTH : n - WIDTH]
    cmp = np.greater if highs else np.less
    ok = np.ones(centre.shape, dtype=bool)
    for offset in (-2, -1, 1, 2):
        neighbour = values[:, WIDTH + offset : n - WIDTH + offset]
        # Comparisons with NaN are False, so NaN never yields a point.
        ok &= cmp(centre, neighbour)
    mask[:, WIDTH : n - WIDTH] = ok
    return mask


def detect_swing_points(high: FloatArray, low: FloatArray) -> SwingPoints:
    """Detect all five-bar swing highs and lows (confirmed at ``i + 2``)."""
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    _validate(high, low)
    n_weeks = high.shape[1]

    parts = []
    for kind, values, highs in (
        (KIND_HIGH, high, True),
        (KIND_LOW, low, False),
    ):
        rows, cols = np.nonzero(_strict_extreme_mask(values, highs=highs))
        parts.append((rows, cols, np.full(rows.shape, kind), values[rows, cols]))

    ticker = np.concatenate([p[0] for p in parts]).astype(np.int64)
    extreme = np.concatenate([p[1] for p in parts]).astype(np.int64)
    kind_arr = np.concatenate([p[2] for p in parts]).astype(np.int8)
    price = np.concatenate([p[3] for p in parts]).astype(np.float64)
    order = np.lexsort((kind_arr, extreme, ticker))
    return SwingPoints(
        ticker=ticker[order],
        extreme_idx=extreme[order],
        confirm_idx=extreme[order] + WIDTH,
        kind=kind_arr[order],
        price=price[order],
        n_weeks=n_weeks,
    )
