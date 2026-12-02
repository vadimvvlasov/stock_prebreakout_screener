"""Wilder ATR and ATR% over (tickers, time) arrays.

The same function serves daily and weekly bars: it receives arrays only and
does no resampling and no calendar logic.

Definitions:

- ``TR[t] = max(High[t] - Low[t], |High[t] - Close[t-1]|, |Low[t] - Close[t-1]|)``
  for ``t >= 1``. ``TR[0]`` is NaN (no previous close, no fallback to
  ``High - Low``).
- Seed: ``ATR[period] = mean(TR[1..period])``. Then
  ``ATR[t] = (ATR[t-1] * (period - 1) + TR[t]) / period`` (Wilder smoothing,
  not EMA span).
- ``ATR% = ATR / Close``; NaN where Close is NaN or <= 0.

NaN handling: a NaN in High, Low or Close at bar t makes TR[t] NaN (and
TR[t+1] NaN if Close[t] is NaN). ATR is NaN from t until a new seed is formed
from ``period`` consecutive valid TRs. No interpolation, no forward fill.
Rows (tickers) are independent.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


def _validate(
    high: FloatArray, low: FloatArray, close: FloatArray, period: int
) -> None:
    if period < 1:
        raise ValueError(f"period must be >= 1, got {period}")
    for name, arr in (("high", high), ("low", low), ("close", close)):
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, time), got {arr.ndim}-D")
    if not (high.shape == low.shape == close.shape):
        raise ValueError(
            f"shape mismatch: high {high.shape}, low {low.shape}, close {close.shape}"
        )


def true_range(high: FloatArray, low: FloatArray, close: FloatArray) -> FloatArray:
    """True range per bar; index 0 and any bar touching a NaN input is NaN."""
    tr = np.full(high.shape, np.nan, dtype=np.float64)
    if high.shape[1] < 2:
        return tr
    prev_close = close[:, :-1]
    # np.maximum propagates NaN, so any NaN operand yields NaN.
    tr[:, 1:] = np.maximum(
        high[:, 1:] - low[:, 1:],
        np.maximum(np.abs(high[:, 1:] - prev_close), np.abs(low[:, 1:] - prev_close)),
    )
    # A NaN Close at bar t also invalidates TR[t] (TR[t+1] is NaN via prev_close).
    tr[np.isnan(close)] = np.nan
    return tr


def wilder_smooth(tr: FloatArray, period: int) -> FloatArray:
    """Wilder smoothing of a TR array, seeded by the mean of ``period`` valid TRs."""
    n_tickers, n_bars = tr.shape
    out = np.full(tr.shape, np.nan, dtype=np.float64)
    run_len = np.zeros(n_tickers, dtype=np.int64)
    run_sum = np.zeros(n_tickers, dtype=np.float64)
    prev = np.full(n_tickers, np.nan, dtype=np.float64)
    for t in range(n_bars):
        cur = tr[:, t]
        valid = ~np.isnan(cur)
        run_len = np.where(valid, run_len + 1, 0)
        run_sum = np.where(valid, run_sum + np.where(valid, cur, 0.0), 0.0)
        seeded = valid & ~np.isnan(prev)
        seeding = valid & np.isnan(prev) & (run_len == period)
        recursive = (prev * (period - 1) + np.where(valid, cur, 0.0)) / period
        prev = np.where(seeded, recursive, np.where(seeding, run_sum / period, np.nan))
        out[:, t] = prev
    return out


def atr_percent(atr_values: FloatArray, close: FloatArray) -> FloatArray:
    """ATR / Close; NaN where Close is NaN or <= 0."""
    ok = np.isfinite(close) & (close > 0)
    out = np.full(atr_values.shape, np.nan, dtype=np.float64)
    np.divide(atr_values, close, out=out, where=ok)
    return out


def atr(
    high: FloatArray, low: FloatArray, close: FloatArray, period: int = 14
) -> tuple[FloatArray, FloatArray]:
    """Return ``(atr, atr_pct)`` with the same (tickers, time) shape as inputs."""
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    _validate(high, low, close, period)
    with np.errstate(invalid="ignore"):
        atr_values = wilder_smooth(true_range(high, low, close), period)
        return atr_values, atr_percent(atr_values, close)
