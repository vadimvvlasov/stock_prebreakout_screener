"""Weekly breakout confirmation (task 47, spec sections 13, 14, ADR-017).

Input is five arrays shaped ``(tickers, weeks)``, one column per completed
calendar week, oldest first, aligned to ``WeeklyPanel.weeks``:

* ``close`` (float): weekly close;
* ``volume`` (float): weekly volume;
* ``atr`` (float): Weekly ATR from ``screener.features.atr.atr`` on the weekly
  high/low/close, the value at that same week. The period (14) is the caller's
  choice; nothing is recomputed here;
* ``resistance`` (float): the level used for week ``w``. It must be the frozen
  level of ADR-014, i.e. ``FrozenBase.resistance`` (#43, #166) on the last
  session of week ``w`` (``WeeklyPanel.week_end[w]``). This function only
  reads the array; it does not recompute or re-freeze anything;
* ``complete`` (bool): ``WeeklyPanel.complete``.

Rule per ticker and week ``w``, comparisons inclusive:

* ``required_close = resistance + buffer_atr * atr``; NaN when the resistance
  or the ATR is NaN, infinite, 0 or negative.
* ``price_ok``: ``required_close`` is known, ``close`` is finite and
  ``close >= required_close``.
* ``avg_volume_10w``: mean volume of weeks ``w-lookback .. w-1`` (week ``w``
  itself is never included). NaN when ``w < lookback`` or any of those weeks
  is incomplete or has a NaN, infinite or negative volume. Nothing is skipped,
  shortened or filled.
* ``volume_ok``: the average is known and positive, ``volume[w]`` is finite and
  positive and ``volume[w] >= volume_multiple * avg_volume_10w``.
* ``confirmed = price_ok & volume_ok & complete``.

Each week is evaluated on its own: a ticker can confirm in several weeks and a
failed week does not block a later one. "First confirmation wins" and the
candidate gate are #46. Only weeks ``0..w`` feed the result for week ``w``.
Rows (tickers) are independent, inputs are not mutated and no file, network
or clock is read.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from screener.features.base_windows import BoolArray, FloatArray

DEFAULT_BUFFER_ATR = 0.5
DEFAULT_VOLUME_MULTIPLE = 1.5
DEFAULT_LOOKBACK_WEEKS = 10


@dataclass(frozen=True)
class BreakoutConfirmation:
    """Per ticker and week, all shaped ``(tickers, weeks)``."""

    confirmed: BoolArray
    price_ok: BoolArray
    volume_ok: BoolArray
    required_close: FloatArray
    avg_volume_10w: FloatArray


def _validate(arrays: dict[str, np.ndarray]) -> None:
    for name, arr in arrays.items():
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, weeks), got {arr.ndim}-D")
    shape = arrays["close"].shape
    for name, arr in arrays.items():
        if arr.shape != shape:
            raise ValueError(f"shape mismatch: {name} {arr.shape}, close {shape}")


def _validate_params(
    buffer_atr: float, volume_multiple: float, lookback_weeks: int
) -> None:
    for name, value in (
        ("buffer_atr", buffer_atr),
        ("volume_multiple", volume_multiple),
    ):
        if not np.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be finite and >= 0, got {value!r}")
    if lookback_weeks < 1:
        raise ValueError(f"lookback_weeks must be >= 1, got {lookback_weeks}")


def _as_bool(name: str, values: BoolArray) -> np.ndarray:
    arr = np.asarray(values)
    if arr.dtype != np.bool_:
        raise ValueError(f"{name} must be a bool array, got dtype {arr.dtype}")
    return arr


def _positive(values: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.isfinite(values) & (values > 0)


def _required_close(
    resistance: np.ndarray, atr: np.ndarray, buffer_atr: float
) -> np.ndarray:
    known = _positive(resistance) & _positive(atr)
    out = np.full(resistance.shape, np.nan, dtype=np.float64)
    np.add(resistance, buffer_atr * atr, out=out, where=known)
    return out


def _average_prior_volume(
    volume: np.ndarray, complete: np.ndarray, lookback: int
) -> np.ndarray:
    """Mean of the ``lookback`` weeks before each week; NaN when any is unusable."""
    n_tickers, n_weeks = volume.shape
    out = np.full((n_tickers, n_weeks), np.nan, dtype=np.float64)
    if n_weeks <= lookback:
        return out
    with np.errstate(invalid="ignore"):
        usable = complete & np.isfinite(volume) & (volume >= 0)
    # Window k covers weeks k .. k+lookback-1, i.e. the weeks before w = k+lookback.
    vol_windows = sliding_window_view(volume, lookback, axis=1)[:, :-1]
    ok_windows = sliding_window_view(usable, lookback, axis=1)[:, :-1]
    all_ok = ok_windows.all(axis=2)
    safe = np.where(ok_windows, vol_windows, 0.0)
    out[:, lookback:] = np.where(all_ok, safe.mean(axis=2), np.nan)
    return out


def confirm_breakouts(
    close: FloatArray,
    volume: FloatArray,
    atr: FloatArray,
    resistance: FloatArray,
    complete: BoolArray,
    *,
    buffer_atr: float = DEFAULT_BUFFER_ATR,
    volume_multiple: float = DEFAULT_VOLUME_MULTIPLE,
    lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
) -> BreakoutConfirmation:
    """Decide for every ticker and completed week whether it confirms a breakout."""
    close = np.asarray(close, dtype=np.float64)
    volume = np.asarray(volume, dtype=np.float64)
    atr = np.asarray(atr, dtype=np.float64)
    resistance = np.asarray(resistance, dtype=np.float64)
    complete = _as_bool("complete", complete)
    _validate(
        {
            "close": close,
            "volume": volume,
            "atr": atr,
            "resistance": resistance,
            "complete": complete,
        }
    )
    _validate_params(buffer_atr, volume_multiple, lookback_weeks)

    required = _required_close(resistance, atr, buffer_atr)
    avg = _average_prior_volume(volume, complete, lookback_weeks)
    with np.errstate(invalid="ignore"):
        price_ok = np.isfinite(close) & np.isfinite(required) & (close >= required)
        volume_ok = (
            _positive(avg) & _positive(volume) & (volume >= volume_multiple * avg)
        )
    return BreakoutConfirmation(
        confirmed=price_ok & volume_ok & complete,
        price_ok=price_ok,
        volume_ok=volume_ok,
        required_close=required,
        avg_volume_10w=avg,
    )
