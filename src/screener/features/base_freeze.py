"""Base boundary freezing (task 43, ADR-014, Q6).

Input is a daily ``close`` array shaped ``(tickers, days)`` and four live
arrays of the same shape: ``resistance``, ``highest_high``, ``lowest_low``
(float) and ``duration_weeks`` (int, ``UNAVAILABLE = -1`` when unknown). The
module reads no bars and does not resample.

Rule, per ticker:

* The freeze day is the first day with ``close > resistance`` (strictly; equal
  does not freeze). Both values must be finite and the live resistance must be
  available (``duration_weeks != UNAVAILABLE``). A NaN or infinite close, or a
  NaN, infinite or unavailable live resistance, never freezes.
* On and after the freeze day the output boundaries (resistance, highest high,
  lowest low, duration) equal the live values of the freeze day and ``frozen``
  is True, whatever the live inputs or later closes do. The freeze day itself
  already reports frozen values.
* Before the freeze day the output equals the live input and ``frozen`` is
  False. Without a freeze day ``freeze_day_idx`` is ``UNAVAILABLE``.
* The freeze is never released here (#165). Candidate states are #46 and
  breakout confirmation is #47.

Only days ``0..t`` feed the result for day ``t``. Rows (tickers) are
independent, inputs are not mutated and nothing is filled or written to disk.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.features.base_windows import (
    UNAVAILABLE,
    BoolArray,
    FloatArray,
    IntArray,
)


@dataclass(frozen=True)
class FrozenBase:
    """Boundaries used per day, shaped ``(tickers, days)``.

    ``freeze_day_idx`` is shaped ``(tickers,)``.
    """

    frozen: BoolArray
    resistance: FloatArray
    highest_high: FloatArray
    lowest_low: FloatArray
    duration_weeks: IntArray
    freeze_day_idx: IntArray


def _validate(close, resistance, highest_high, lowest_low, duration_weeks) -> None:
    arrays = {
        "close": close,
        "resistance": resistance,
        "highest_high": highest_high,
        "lowest_low": lowest_low,
        "duration_weeks": duration_weeks,
    }
    for name, arr in arrays.items():
        if arr.ndim != 2:
            raise ValueError(f"{name} must be 2-D (tickers, days), got {arr.ndim}-D")
    for name, arr in arrays.items():
        if arr.shape != close.shape:
            raise ValueError(f"shape mismatch: {name} {arr.shape}, close {close.shape}")


def freeze_base_boundaries(
    close: FloatArray,
    resistance: FloatArray,
    highest_high: FloatArray,
    lowest_low: FloatArray,
    duration_weeks: IntArray,
) -> FrozenBase:
    """Freeze boundaries at the first close strictly above the live resistance."""
    close = np.asarray(close, dtype=np.float64)
    resistance = np.asarray(resistance, dtype=np.float64)
    highest_high = np.asarray(highest_high, dtype=np.float64)
    lowest_low = np.asarray(lowest_low, dtype=np.float64)
    duration_weeks = np.asarray(duration_weeks, dtype=np.int64)
    _validate(close, resistance, highest_high, lowest_low, duration_weeks)
    n_tickers, n_days = close.shape

    with np.errstate(invalid="ignore"):
        trigger = (
            np.isfinite(close)
            & np.isfinite(resistance)
            & (duration_weeks != UNAVAILABLE)
            & (close > resistance)
        )
    has_freeze = trigger.any(axis=1) if n_days else np.zeros(n_tickers, dtype=bool)
    first = np.argmax(trigger, axis=1) if n_days else np.zeros(n_tickers, np.int64)
    freeze_idx = np.where(has_freeze, first, UNAVAILABLE).astype(np.int64)

    days = np.arange(n_days)[None, :]
    frozen = has_freeze[:, None] & (days >= freeze_idx[:, None])
    rows = np.arange(n_tickers)
    safe = np.where(has_freeze, first, 0)

    def _carry(live: np.ndarray) -> np.ndarray:
        if n_days == 0:
            return live.copy()
        at_freeze = live[rows, safe][:, None]
        return np.where(frozen, at_freeze, live)

    return FrozenBase(
        frozen=frozen,
        resistance=_carry(resistance),
        highest_high=_carry(highest_high),
        lowest_low=_carry(lowest_low),
        duration_weeks=_carry(duration_weeks),
        freeze_day_idx=freeze_idx,
    )
