"""Completed weekly bars for notebooks, built with the screener's own resampler.

Wraps ``screener.data.weekly_resampler.resample_weekly`` so notebooks show the
same weeks the screener sees: only weeks whose last NYSE session is on or before
the last bar, and only weeks with a full bar for every session. Daily rows that
are not NYSE sessions (synthetic holidays) are dropped first.
"""

from __future__ import annotations

from functools import cache

import numpy as np
import pandas as pd

from screener.calendars.nyse import NyseCalendar
from screener.calendars.protocol import SUPPORTED_END, SUPPORTED_START
from screener.data.panel_loader import FIELDS, NO_BAR, VALID, Panel
from screener.data.weekly_resampler import resample_weekly
from screener.domain.enums import AdjustmentMode

COLUMNS = ("Open", "High", "Low", "Close", "Volume")
_TICKER = "X"


@cache
def _calendar() -> NyseCalendar:
    return NyseCalendar()


def _sessions_only(daily: pd.DataFrame) -> pd.DataFrame:
    calendar = _calendar()
    days = [ts.date() for ts in daily.index]
    keep = [
        SUPPORTED_START <= d <= SUPPORTED_END and calendar.is_session(d) for d in days
    ]
    return daily.loc[keep]


def _panel(daily: pd.DataFrame) -> Panel:
    arrays = {
        name: daily[column].to_numpy(dtype=float)[np.newaxis, :]
        for name, column in zip(FIELDS, COLUMNS, strict=True)
    }
    # Notebook data has no per-bar quality source and the weekly resampler does not
    # read quality; a cell is VALID only where a close exists, otherwise NO_BAR.
    quality = np.where(np.isnan(arrays["close"]), NO_BAR, VALID).astype(np.int8)
    return Panel(
        tickers=(_TICKER,),
        dates=tuple(ts.date() for ts in daily.index),
        quality=quality,
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="notebook",
        snapshot_hash="notebook",
        **arrays,
    )


def to_weekly(daily: pd.DataFrame) -> pd.DataFrame:
    """Completed weekly OHLCV bars, indexed by each week's last session.

    Returns an empty frame (with the OHLCV columns) when no week is complete.
    ``daily.attrs`` is carried over, so the ``synthetic`` flag survives.
    """
    empty = pd.DataFrame(columns=list(COLUMNS), dtype=float)
    empty.attrs = dict(daily.attrs)
    sessions = _sessions_only(daily.sort_index())
    if sessions.empty:
        return empty

    as_of = sessions.index[-1].date()
    weekly = resample_weekly(_panel(sessions), _calendar(), as_of)
    done = weekly.complete[0]
    if not done.any():
        return empty

    index = pd.DatetimeIndex(
        [pd.Timestamp(d) for d, ok in zip(weekly.week_end, done, strict=True) if ok]
    )
    if daily.index.tz is not None:
        index = index.tz_localize(daily.index.tz)
    frame = pd.DataFrame(
        {
            column: getattr(weekly, name)[0][done]
            for name, column in zip(FIELDS, COLUMNS, strict=True)
        },
        index=index,
    )
    frame.attrs = dict(daily.attrs)
    return frame
