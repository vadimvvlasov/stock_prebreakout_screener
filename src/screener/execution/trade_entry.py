"""Trade entry, stop and target from confirmed signals (task 48, spec 15.1, 15.2, ADR-020).

Input is four 1-D float arrays shaped ``(signals,)``, one element per confirmed
breakout signal (ticker and confirming week ``w``):

* ``signal_close``: the weekly close of the confirming week ``w``. Analytics
  only; it is returned unchanged and never used as the entry price;
* ``resistance``: the frozen level used by the confirmation,
  ``PanelBreakoutConfirmation.weekly_resistance[:, w]`` (ADR-014, ADR-017);
* ``weekly_atr``: the Weekly ATR(14) used by the confirmation,
  ``PanelBreakoutConfirmation.weekly_atr[:, w]`` (the value at week ``w``,
  ADR-017);
* ``entry_open``: the daily open of the first session after the signal session
  ``week_end[w]``, from the same ``Panel`` (same adjustment mode) as the
  resistance and the ATR.

This function only reads the arrays. It does not recompute ATR or resistance,
look up sessions or shift the entry to a later session (building these inputs
from the panels is #197).

Levels per signal:

* ``stop = resistance - stop_atr * weekly_atr``, from signal-time inputs only;
  ``entry_open`` never changes it;
* ``risk = entry - stop`` (R) and ``target = entry + target_r * risk``, where
  ``entry`` is the actual next-session open.

Status, first match wins (ADR-020):

1. ``invalid_levels``: ``resistance`` or ``weekly_atr`` is NaN, infinite, 0 or
   negative, or the computed stop is not finite or ``<= 0``. ``stop`` is NaN;
2. ``entry_unavailable``: ``entry_open`` is NaN, infinite, 0 or negative;
3. ``gap_through_stop``: ``entry_open <= stop``. No trade;
4. ``risk_too_large``: ``risk > max_risk_atr * weekly_atr`` (risk equal to the
   cap is allowed). No trade; ``risk`` is kept for analytics;
5. ``entered``.

``entry`` is the actual open whenever that open is finite and positive, for
every status (analytics), and NaN otherwise. ``target`` is set only for
``entered``; ``risk`` only for ``entered`` and ``risk_too_large``. A NaN or
infinite ``signal_close`` does not change the status. Signals are independent,
inputs are not mutated and no file, network or clock is read.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.domain.enums import EntryStatus
from screener.features.base_windows import FloatArray

DEFAULT_STOP_ATR = 1.0
DEFAULT_TARGET_R = 2.0
DEFAULT_MAX_RISK_ATR = 3.0

ObjectArray = np.ndarray


@dataclass(frozen=True)
class TradeEntries:
    """Per signal, all shaped ``(signals,)``. ``status`` holds ``EntryStatus``."""

    status: ObjectArray
    entry: FloatArray
    stop: FloatArray
    risk: FloatArray
    target: FloatArray
    signal_close: FloatArray


def _validate(arrays: dict[str, np.ndarray]) -> None:
    for name, arr in arrays.items():
        if arr.ndim != 1:
            raise ValueError(f"{name} must be 1-D (signals,), got {arr.ndim}-D")
    shape = arrays["signal_close"].shape
    for name, arr in arrays.items():
        if arr.shape != shape:
            raise ValueError(
                f"shape mismatch: {name} {arr.shape}, signal_close {shape}"
            )


def _validate_params(**params: float) -> None:
    for name, value in params.items():
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and > 0, got {value!r}")


def _positive(values: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.isfinite(values) & (values > 0)


def compute_trade_entries(
    signal_close: FloatArray,
    resistance: FloatArray,
    weekly_atr: FloatArray,
    entry_open: FloatArray,
    *,
    stop_atr: float = DEFAULT_STOP_ATR,
    target_r: float = DEFAULT_TARGET_R,
    max_risk_atr: float = DEFAULT_MAX_RISK_ATR,
) -> TradeEntries:
    """Turn confirmed signals into entry, stop, R and target with a status."""
    signal_close = np.asarray(signal_close, dtype=np.float64)
    resistance = np.asarray(resistance, dtype=np.float64)
    weekly_atr = np.asarray(weekly_atr, dtype=np.float64)
    entry_open = np.asarray(entry_open, dtype=np.float64)
    _validate(
        {
            "signal_close": signal_close,
            "resistance": resistance,
            "weekly_atr": weekly_atr,
            "entry_open": entry_open,
        }
    )
    _validate_params(stop_atr=stop_atr, target_r=target_r, max_risk_atr=max_risk_atr)

    n = signal_close.shape[0]
    with np.errstate(over="ignore", invalid="ignore"):
        return _compute(
            signal_close,
            resistance,
            weekly_atr,
            entry_open,
            n,
            stop_atr=stop_atr,
            target_r=target_r,
            max_risk_atr=max_risk_atr,
        )


def _compute(
    signal_close: np.ndarray,
    resistance: np.ndarray,
    weekly_atr: np.ndarray,
    entry_open: np.ndarray,
    n: int,
    *,
    stop_atr: float,
    target_r: float,
    max_risk_atr: float,
) -> TradeEntries:
    levels_known = _positive(resistance) & _positive(weekly_atr)
    stop = np.full(n, np.nan, dtype=np.float64)
    np.subtract(resistance, stop_atr * weekly_atr, out=stop, where=levels_known)
    levels_ok = _positive(stop)
    stop[~levels_ok] = np.nan

    open_ok = _positive(entry_open)
    entry = np.where(open_ok, entry_open, np.nan)
    candidate = levels_ok & open_ok
    with np.errstate(invalid="ignore"):
        above_stop = candidate & (entry > stop)
        computed_risk = entry - stop
        within_cap = above_stop & (computed_risk <= max_risk_atr * weekly_atr)

    risk = np.where(above_stop, computed_risk, np.nan)
    target = np.full(n, np.nan, dtype=np.float64)
    np.add(entry, target_r * risk, out=target, where=within_cap)

    # np.full would coerce a StrEnum to plain str; fill element-wise instead.
    status = np.empty(n, dtype=object)
    status[:] = [EntryStatus.ENTERED] * n
    status[above_stop & ~within_cap] = EntryStatus.RISK_TOO_LARGE
    status[candidate & ~above_stop] = EntryStatus.GAP_THROUGH_STOP
    status[levels_ok & ~open_ok] = EntryStatus.ENTRY_UNAVAILABLE
    status[~levels_ok] = EntryStatus.INVALID_LEVELS

    return TradeEntries(
        status=status,
        entry=entry,
        stop=stop,
        risk=risk,
        target=target,
        signal_close=signal_close.copy(),
    )
