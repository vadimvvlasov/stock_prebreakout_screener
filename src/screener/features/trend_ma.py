"""Price above a rising 30-week simple moving average over (tickers, weeks) arrays.

Definitions (spec section 5, "price above a rising 30W MA"):

- ``sma[t] = mean(close[t-window+1 .. t])``: the plain mean of ``window``
  consecutive weekly closes including week ``t``. NaN if any close in the
  window is NaN. No partial window, no interpolation, no forward fill.
- ``rising[t] = sma[t] > sma[t - rising_lookback]`` (strictly greater); both
  SMA values must be valid.
- ``above[t] = close[t] > sma[t]`` (strictly greater).
- ``trend_ok[t] = above[t] AND rising[t]``: a ``bool`` array, never NaN.

Why ``rising_lookback = 4``: four weeks is about one month, long enough that
the comparison is not one week of noise and short enough that a turn in the
trend shows up within a month. The spec gives no number; the value is fixed
for v1 and both ``window`` and ``rising_lookback`` stay overridable.

With the defaults the first valid SMA is at week 29 and the first week where
``rising`` can be true is week 33. Earlier weeks, series shorter than
``window`` and an empty weeks axis give ``False``. A NaN close at week ``w``
makes ``sma`` NaN for ``w .. w+window-1`` and ``rising`` False up to
``w+window-1+rising_lookback``.

The functions do no resampling and no calendar logic. The caller passes
``WeeklyPanel.close`` where incomplete weeks are already NaN; it must not pass
a partial week's close as if it were final. Non-positive or infinite closes
are not special-cased: bar quality masking is the caller's responsibility.
Weekly values at ``t`` use only weeks ``<= t`` (no look-ahead). Rows (tickers)
are independent.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]

DEFAULT_WINDOW = 30
DEFAULT_RISING_LOOKBACK = 4


def _validate(close: FloatArray, window: int, rising_lookback: int) -> None:
    if close.ndim != 2:
        raise ValueError(f"close must be 2-D (tickers, weeks), got {close.ndim}-D")
    if window < 1:
        raise ValueError(f"window must be >= 1, got {window}")
    if rising_lookback < 1:
        raise ValueError(f"rising_lookback must be >= 1, got {rising_lookback}")


def sma(close: FloatArray, window: int = DEFAULT_WINDOW) -> FloatArray:
    """Simple moving average; NaN until a full window of valid closes exists."""
    close = np.asarray(close, dtype=np.float64)
    _validate(close, window, 1)
    out = np.full(close.shape, np.nan, dtype=np.float64)
    n_weeks = close.shape[1]
    if n_weeks < window:
        return out
    windows = np.lib.stride_tricks.sliding_window_view(close, window, axis=1)
    # mean over each window directly: a NaN anywhere gives NaN, and no
    # cumulative-sum rounding leaks from neighbouring windows.
    out[:, window - 1 :] = windows.mean(axis=2)
    return out


def rising(
    sma_values: FloatArray, rising_lookback: int = DEFAULT_RISING_LOOKBACK
) -> BoolArray:
    """``sma[t] > sma[t - rising_lookback]``; False if either value is NaN."""
    sma_values = np.asarray(sma_values, dtype=np.float64)
    _validate(sma_values, 1, rising_lookback)
    out = np.zeros(sma_values.shape, dtype=np.bool_)
    if sma_values.shape[1] <= rising_lookback:
        return out
    with np.errstate(invalid="ignore"):
        # Comparisons with NaN are False, so invalid pairs fail closed.
        out[:, rising_lookback:] = (
            sma_values[:, rising_lookback:] > sma_values[:, :-rising_lookback]
        )
    return out


def above(close: FloatArray, sma_values: FloatArray) -> BoolArray:
    """``close[t] > sma[t]``; False if either value is NaN."""
    close = np.asarray(close, dtype=np.float64)
    sma_values = np.asarray(sma_values, dtype=np.float64)
    if close.shape != sma_values.shape:
        raise ValueError(f"shape mismatch: close {close.shape}, sma {sma_values.shape}")
    with np.errstate(invalid="ignore"):
        return np.asarray(close > sma_values, dtype=np.bool_)


def trend_ok(
    close: FloatArray,
    *,
    window: int = DEFAULT_WINDOW,
    rising_lookback: int = DEFAULT_RISING_LOOKBACK,
) -> BoolArray:
    """Boolean (tickers, weeks) array: close above a rising ``window``-week SMA."""
    close = np.asarray(close, dtype=np.float64)
    _validate(close, window, rising_lookback)
    sma_values = sma(close, window)
    return above(close, sma_values) & rising(sma_values, rising_lookback)
