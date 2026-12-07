"""Weekly breakout confirmation read from the panels, mapped to days (#181, ADR-017).

Steps:

1. Weekly ATR = ``atr(high, low, close, ATR_PERIOD)[0]`` (#28) on the weekly
   bars with incomplete ticker-weeks ``NaN``, the same cut as
   ``decision_week_features`` (#168). Over all panel weeks: the value at
   week ``w`` only reads weeks ``0..w``.
2. Weekly resistance ``[:, w]`` = ``frozen.resistance`` (#166, ADR-014) on the
   session ``week_end[w]``, i.e. the level frozen or carried on that day.
3. ``confirm_breakouts`` (#47, ADR-017) unchanged on all panel weeks with the
   weekly ``close``, ``volume`` and ``complete``.
4. ``daily_confirmed[i, d]`` is ``confirmed[i, w]`` when ``daily.dates[d]`` is
   ``week_end[w]``, else False. The unfinished current week has no weekly
   column and never confirms.

Rows follow ``weekly.tickers``, columns follow ``daily.dates``. Caller errors
raise ``ValueError``: the ``check_panels`` cases, boundaries built for other
tickers or dates, and a ``week_end`` that is not a daily date. Inputs are
not mutated.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.features.atr import atr
from screener.features.base_freeze_panel import PanelFrozenBase, check_boundaries
from screener.features.base_windows import BoolArray, FloatArray, IntArray
from screener.features.breakout_confirmation import (
    DEFAULT_BUFFER_ATR,
    DEFAULT_LOOKBACK_WEEKS,
    DEFAULT_VOLUME_MULTIPLE,
    BreakoutConfirmation,
    confirm_breakouts,
)
from screener.features.panel_checks import check_panels
from screener.features.panel_weeks import weekly_field
from screener.features.score_panel import ATR_PERIOD


@dataclass(frozen=True)
class PanelBreakoutConfirmation:
    """Weekly inputs and result, plus the daily flag; rows follow ``tickers``.

    ``weekly_resistance`` and ``weekly_atr`` are shaped ``(tickers, weeks)``,
    ``daily_confirmed`` is shaped ``(tickers, days)``.
    """

    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    weekly_resistance: FloatArray
    weekly_atr: FloatArray
    confirmation: BreakoutConfirmation
    daily_confirmed: BoolArray


def week_end_day_idx(weekly: WeeklyPanel, daily: Panel) -> IntArray:
    """Per week: index in ``daily.dates`` of ``week_end``; ``ValueError`` if absent."""
    position = {day: d for d, day in enumerate(daily.dates)}
    off = [end for end in weekly.week_end if end not in position]
    if off:
        raise ValueError(f"weekly week_end not in the daily dates: {off}")
    return np.array([position[end] for end in weekly.week_end], dtype=np.int64)


def weekly_atr(weekly: WeeklyPanel) -> FloatArray:
    """Weekly ATR on all panel weeks, incomplete ticker-weeks ``NaN`` (#28)."""
    n = len(weekly.week_end)
    high = weekly_field(weekly, weekly.high, n)
    low = weekly_field(weekly, weekly.low, n)
    close = weekly_field(weekly, weekly.close, n)
    return atr(high, low, close, ATR_PERIOD)[0]


def breakout_confirmation_from_panel(
    weekly: WeeklyPanel,
    daily: Panel,
    boundaries: PanelFrozenBase,
    *,
    buffer_atr: float = DEFAULT_BUFFER_ATR,
    volume_multiple: float = DEFAULT_VOLUME_MULTIPLE,
    lookback_weeks: int = DEFAULT_LOOKBACK_WEEKS,
) -> PanelBreakoutConfirmation:
    """Confirm breakouts on completed weeks and flag each week's last session."""
    check_panels(weekly, daily)
    check_boundaries(weekly, daily, boundaries)
    end_days = week_end_day_idx(weekly, daily)
    n_tickers, n_weeks = len(weekly.tickers), len(weekly.week_end)

    resistance = np.asarray(boundaries.frozen.resistance, dtype=np.float64)[
        :, end_days
    ].reshape(n_tickers, n_weeks)
    atr_values = weekly_atr(weekly)
    confirmation = confirm_breakouts(
        np.asarray(weekly.close, dtype=np.float64).reshape(n_tickers, n_weeks),
        np.asarray(weekly.volume, dtype=np.float64).reshape(n_tickers, n_weeks),
        atr_values,
        resistance,
        np.asarray(weekly.complete, dtype=bool).reshape(n_tickers, n_weeks),
        buffer_atr=buffer_atr,
        volume_multiple=volume_multiple,
        lookback_weeks=lookback_weeks,
    )
    daily_confirmed = np.zeros((n_tickers, len(daily.dates)), dtype=bool)
    daily_confirmed[:, end_days] = confirmation.confirmed
    return PanelBreakoutConfirmation(
        tickers=tuple(weekly.tickers),
        dates=tuple(daily.dates),
        weekly_resistance=resistance,
        weekly_atr=atr_values,
        confirmation=confirmation,
        daily_confirmed=daily_confirmed,
    )
