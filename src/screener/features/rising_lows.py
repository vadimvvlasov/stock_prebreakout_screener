"""Rising weekly swing lows check (spec section 7.4, ADR-006).

The function receives confirmed swing-low prices, their week indices and one
weekly ATR(14) value. It reads no bars, so it cannot look ahead: the caller
supplies only lows known as of the decision week.

Classifying each consecutive change (``ChangeRule``) is separate from the share
and slope computation (``check_rising_lows``), so the tolerance rule can be
swapped. The default rule is ``AtrToleranceRule``: a change is positive when
the low rises, tolerated when it is equal or lower by at most 0.25 ATR, and
negative otherwise. Tolerated changes are neutral: they stay in the share
denominator and do not count as positive.

Malformed shapes (different lengths, not 1-D) raise ``ValueError``. Invalid
values (ATR missing, non-finite or <= 0; price non-finite or <= 0; week
indices not strictly increasing) give a not-passing result. Nothing is
dropped, repaired or invented, and ATR is never estimated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]

MIN_LOWS = 3
MIN_POSITIVE_SHARE = 0.60
TOLERANCE_ATR = 0.25

POSITIVE = 1
TOLERATED = 0
NEGATIVE = -1


class ChangeRule(Protocol):
    """Strategy labelling each change POSITIVE, TOLERATED or NEGATIVE."""

    def classify(self, changes: FloatArray, atr: float) -> IntArray: ...


class AtrToleranceRule:
    """``d > 0`` positive; ``-tol <= d <= 0`` tolerated; else negative."""

    def __init__(self, tolerance_atr: float = TOLERANCE_ATR) -> None:
        self.tolerance_atr = tolerance_atr

    def classify(self, changes: FloatArray, atr: float) -> IntArray:
        tol = self.tolerance_atr * atr
        labels = np.full(changes.shape, NEGATIVE, dtype=np.int64)
        labels[changes >= -tol] = TOLERATED
        labels[changes > 0] = POSITIVE
        return labels


@dataclass(frozen=True)
class RisingLows:
    """Result. ``positive_share``, ``slope`` and ``slope_atr`` are None when
    not computed (too few lows or invalid input). ``slope`` is price per week,
    ``slope_atr`` is ATR per week."""

    passed: bool
    n_lows: int
    n_changes: int
    n_positive: int
    n_tolerated: int
    n_negative: int
    positive_share: float | None
    slope: float | None
    slope_atr: float | None
    enough_lows: bool
    share_ok: bool
    slope_ok: bool


def _failed(n_lows: int, enough_lows: bool = False) -> RisingLows:
    return RisingLows(
        passed=False,
        n_lows=n_lows,
        n_changes=0,
        n_positive=0,
        n_tolerated=0,
        n_negative=0,
        positive_share=None,
        slope=None,
        slope_atr=None,
        enough_lows=enough_lows,
        share_ok=False,
        slope_ok=False,
    )


def _valid_atr(atr: float | None) -> bool:
    if atr is None:
        return False
    try:
        value = float(atr)
    except (TypeError, ValueError):
        return False
    return bool(np.isfinite(value) and value > 0)


def _slope(weeks: FloatArray, y: FloatArray) -> float:
    """Least-squares slope of ``y`` on ``weeks``; exactly 0.0 for equal ``y``."""
    n = len(y)
    y = y - y[0]  # shift keeps equal values exactly 0
    sx = float(weeks.sum())
    sxx = float((weeks * weeks).sum())
    sy = float(y.sum())
    sxy = float((weeks * y).sum())
    return (n * sxy - sx * sy) / (n * sxx - sx * sx)


def check_rising_lows(
    low_prices: FloatArray,
    low_weeks: IntArray,
    atr: float | None,
    rule: ChangeRule | None = None,
) -> RisingLows:
    """Check rising swing lows per ADR-006.

    ``low_prices`` and ``low_weeks`` are chronological and of equal length.
    Raises ``ValueError`` for mismatched length or non-1-D input.
    """
    prices = np.asarray(low_prices, dtype=np.float64)
    weeks = np.asarray(low_weeks, dtype=np.float64)
    if prices.ndim != 1 or weeks.ndim != 1:
        raise ValueError("low_prices and low_weeks must be 1-D")
    if len(prices) != len(weeks):
        raise ValueError(
            f"length mismatch: {len(prices)} prices, {len(weeks)} week indices"
        )
    n = len(prices)
    if not _valid_atr(atr):
        return _failed(n)
    atr_value = float(atr)  # type: ignore[arg-type]
    if not (np.all(np.isfinite(prices)) and np.all(prices > 0)):
        return _failed(n)
    if not np.all(np.isfinite(weeks)) or np.any(np.diff(weeks) <= 0):
        return _failed(n)
    if n < MIN_LOWS:
        return _failed(n)

    rule = rule or AtrToleranceRule()
    labels = rule.classify(np.diff(prices), atr_value)
    n_changes = len(labels)
    n_positive = int(np.count_nonzero(labels == POSITIVE))
    share = n_positive / n_changes
    slope_atr = _slope(weeks, prices / atr_value)
    share_ok = share >= MIN_POSITIVE_SHARE
    slope_ok = slope_atr > 0
    return RisingLows(
        passed=share_ok and slope_ok,
        n_lows=n,
        n_changes=n_changes,
        n_positive=n_positive,
        n_tolerated=int(np.count_nonzero(labels == TOLERATED)),
        n_negative=int(np.count_nonzero(labels == NEGATIVE)),
        positive_share=share,
        slope=slope_atr * atr_value,
        slope_atr=slope_atr,
        enough_lows=True,
        share_ok=share_ok,
        slope_ok=slope_ok,
    )
