"""Price and liquidity filter: close above a minimum and enough dollar volume.

Pure pandas/NumPy domain code. The caller passes unadjusted (raw) close.
Every result for date t uses only rows up to and including t.
"""

from __future__ import annotations

import numbers

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

DEFAULT_MIN_PRICE = 5.0
DEFAULT_MIN_AVG_DOLLAR_VOLUME = 10_000_000.0
DEFAULT_WINDOW = 20


def _validate_frame(name: str, frame: pd.DataFrame) -> None:
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{name} must be a pandas DataFrame")
    if not frame.index.is_unique:
        raise ValueError(f"{name} index has duplicate dates")
    if not frame.index.is_monotonic_increasing:
        raise ValueError(f"{name} index must be sorted ascending")


def _validate_inputs(close: pd.DataFrame, volume: pd.DataFrame) -> None:
    _validate_frame("close", close)
    _validate_frame("volume", volume)
    if not close.index.equals(volume.index):
        raise ValueError("close and volume must have the same index")
    if not close.columns.equals(volume.columns):
        raise ValueError("close and volume must have the same columns")


def _to_float_array(frame: pd.DataFrame) -> np.ndarray:
    """Convert to float64; non-numeric cells (and booleans) become NaN."""

    def cell(value: object) -> float:
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
            return np.nan
        return float(value)

    if frame.size == 0:
        return np.empty(frame.shape, dtype=float)
    return np.array(
        [[cell(v) for v in row] for row in frame.to_numpy(dtype=object)], dtype=float
    )


def average_dollar_volume(
    close: pd.DataFrame,
    volume: pd.DataFrame,
    window: int = DEFAULT_WINDOW,
) -> pd.DataFrame:
    """Mean of close x volume over the `window` rows ending at each date.

    NaN where fewer than `window` rows exist or any bar in the window is invalid.
    """
    _validate_inputs(close, volume)
    if window < 1:
        raise ValueError("window must be at least 1")

    c = _to_float_array(close)
    v = _to_float_array(volume)
    with np.errstate(invalid="ignore", over="ignore"):
        valid = np.isfinite(c) & np.isfinite(v) & (c > 0) & (v >= 0)
        dollars = np.where(valid, c * v, np.nan)
        dollars[~np.isfinite(dollars)] = np.nan

    out = np.full(dollars.shape, np.nan)
    if dollars.shape[0] >= window:
        windows = sliding_window_view(dollars, window, axis=0)
        with np.errstate(invalid="ignore", over="ignore"):
            means = windows.mean(axis=2)
        means[~np.isfinite(means)] = np.nan
        out[window - 1 :] = means
    return pd.DataFrame(out, index=close.index, columns=close.columns)


def price_liquidity_filter(
    close: pd.DataFrame,
    volume: pd.DataFrame,
    min_price: float = DEFAULT_MIN_PRICE,
    min_avg_dollar_volume: float = DEFAULT_MIN_AVG_DOLLAR_VOLUME,
    window: int = DEFAULT_WINDOW,
) -> pd.DataFrame:
    """Boolean frame: close > min_price and average dollar volume >= minimum.

    Unknown or invalid input gives False, never NaN.
    """
    avg = average_dollar_volume(close, volume, window)
    price = pd.DataFrame(
        _to_float_array(close), index=close.index, columns=close.columns
    )
    price_ok = price > min_price  # NaN compares False
    liquid_ok = avg >= min_avg_dollar_volume  # NaN compares False
    return (price_ok & liquid_ok).astype(bool)
