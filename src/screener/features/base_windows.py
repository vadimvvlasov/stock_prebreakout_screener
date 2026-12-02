"""Base window enumeration over (tickers, weeks) arrays.

Definitions (spec section 7.2, task 33):

The decision week is the last column. For each length ``L`` in
``min_weeks..max_weeks`` (inclusive) the window is the last ``L`` weekly rows,
``weeks-L .. weeks-1``, and includes the decision week.

* ``depth = (HH - LL) / HH`` as a fraction (0.25 means 25%), with ``HH`` the
  max of ``high`` and ``LL`` the min of ``low`` over the window. No rounding.
* A bar is invalid if its high or low is NaN or inf, if either is ``<= 0``, or
  if ``high < low``. A window containing an invalid bar is invalid. NaN is
  never filled or skipped. An invalid bar ``k`` weeks back (``k = 0`` is the
  decision week) only invalidates windows with ``L > k``.
* A window longer than the history is invalid.
* ``eligible`` is ``valid and depth <= max_depth``, compared without epsilon.
  Ineligible windows stay in the result with their depth.

Invalid windows carry ``start_idx = -1`` and NaN for HH, LL and depth. Only
rows ``0..t`` feed the result for decision week ``t``, so appending later data
never changes it. Choosing among windows (Q5) and freezing boundaries (Q6) are
not decided here. Rows (tickers) are independent. Weekly resampling is the
caller's responsibility.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]

DEFAULT_MIN_WEEKS = 13
DEFAULT_MAX_WEEKS = 52
DEFAULT_MAX_DEPTH = 0.25
UNAVAILABLE = -1


@dataclass(frozen=True)
class BaseWindows:
    """Windows per ticker as parallel arrays shaped ``(tickers, n_lengths)``.

    ``lengths`` has shape ``(n_lengths,)``: ``min_weeks..max_weeks`` in order.
    """

    lengths: IntArray
    start_idx: IntArray
    highest_high: FloatArray
    lowest_low: FloatArray
    depth: FloatArray
    valid: BoolArray
    eligible: BoolArray


def _validate(
    high: FloatArray,
    low: FloatArray,
    min_weeks: int,
    max_weeks: int,
    max_depth: float,
) -> None:
    for name, arr in (("high", high), ("low", low)):
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, weeks), got {arr.ndim}-D")
    if high.shape != low.shape:
        raise ValueError(f"shape mismatch: high {high.shape}, low {low.shape}")
    if min_weeks < 1:
        raise ValueError(f"min_weeks must be >= 1, got {min_weeks}")
    if max_weeks < min_weeks:
        raise ValueError(f"max_weeks must be >= min_weeks, got {max_weeks}")
    if not np.isfinite(max_depth) or not max_depth > 0:
        raise ValueError(f"max_depth must be finite and > 0, got {max_depth}")


def _valid_bars(high: FloatArray, low: FloatArray) -> BoolArray:
    """Per-bar validity: finite, positive and ``high >= low``."""
    with np.errstate(invalid="ignore"):
        return (
            np.isfinite(high)
            & np.isfinite(low)
            & (high > 0)
            & (low > 0)
            & (high >= low)
        )


def _trailing_valid_run(bar_ok: BoolArray) -> IntArray:
    """Count of consecutive valid bars ending at the last column, per ticker."""
    n_tickers, n_weeks = bar_ok.shape
    if n_weeks == 0:
        return np.zeros(n_tickers, dtype=np.int64)
    reversed_ok = bar_ok[:, ::-1]
    has_invalid = ~reversed_ok.all(axis=1)
    first_invalid = np.argmin(reversed_ok, axis=1)
    return np.where(has_invalid, first_invalid, n_weeks).astype(np.int64)


def enumerate_base_windows(
    high: FloatArray,
    low: FloatArray,
    *,
    min_weeks: int = DEFAULT_MIN_WEEKS,
    max_weeks: int = DEFAULT_MAX_WEEKS,
    max_depth: float = DEFAULT_MAX_DEPTH,
) -> BaseWindows:
    """Enumerate base windows of ``min_weeks..max_weeks`` ending at the last week.

    ``high`` and ``low`` are float arrays shaped ``(tickers, weeks)``; the last
    column is the decision week. Inputs are not mutated.
    """
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    _validate(high, low, min_weeks, max_weeks, max_depth)
    n_tickers, n_weeks = high.shape

    lengths = np.arange(min_weeks, max_weeks + 1, dtype=np.int64)
    n_lengths = lengths.size

    bar_ok = _valid_bars(high, low)
    run = _trailing_valid_run(bar_ok)
    valid = (lengths[None, :] <= n_weeks) & (lengths[None, :] <= run[:, None])

    hh = np.full((n_tickers, n_lengths), np.nan)
    ll = np.full((n_tickers, n_lengths), np.nan)
    if n_weeks > 0:
        # Invalid bars get a harmless placeholder; their windows are masked out.
        safe_high = np.where(bar_ok, high, 1.0)[:, ::-1]
        safe_low = np.where(bar_ok, low, 1.0)[:, ::-1]
        run_max = np.maximum.accumulate(safe_high, axis=1)
        run_min = np.minimum.accumulate(safe_low, axis=1)
        cols = np.minimum(lengths, n_weeks) - 1
        hh = np.where(valid, run_max[:, cols], np.nan)
        ll = np.where(valid, run_min[:, cols], np.nan)

    depth = np.full((n_tickers, n_lengths), np.nan)
    np.divide(hh - ll, hh, out=depth, where=valid)
    with np.errstate(invalid="ignore"):
        eligible = valid & (depth <= max_depth)

    start_idx = np.where(valid, n_weeks - lengths[None, :], UNAVAILABLE).astype(
        np.int64
    )
    return BaseWindows(
        lengths=lengths,
        start_idx=start_idx,
        highest_high=hh,
        lowest_low=ll,
        depth=depth,
        valid=valid,
        eligible=eligible,
    )
