"""NYSE (XNYS) trading calendar backed by `exchange_calendars`."""

from __future__ import annotations

import datetime as dt
from importlib.metadata import version

import exchange_calendars as xcals
import pandas as pd

from screener.calendars.protocol import (
    SUPPORTED_END,
    SUPPORTED_START,
    CalendarRangeError,
    CalendarSource,
    IsoWeek,
)

_LIBRARY = "exchange_calendars"
_CODE = "XNYS"


def _check_date(day: object) -> dt.date:
    # datetime (and pandas.Timestamp) subclass date, so reject them explicitly.
    if isinstance(day, dt.datetime) or not isinstance(day, dt.date):
        raise TypeError(f"expected datetime.date, got {type(day).__name__}")
    if not SUPPORTED_START <= day <= SUPPORTED_END:
        raise CalendarRangeError(
            f"{day} outside supported range {SUPPORTED_START}..{SUPPORTED_END}"
        )
    return day


class NyseCalendar:
    """`TradingCalendar` implementation for the NYSE."""

    def __init__(self) -> None:
        self._cal = xcals.get_calendar(
            _CODE,
            start=pd.Timestamp(SUPPORTED_START),
            end=pd.Timestamp(SUPPORTED_END),
        )
        self._sessions = tuple(ts.date() for ts in self._cal.sessions)
        self._session_set = frozenset(self._sessions)
        self._early = frozenset(ts.date() for ts in self._cal.early_closes)
        self._source = CalendarSource(
            name=_LIBRARY, version=version(_LIBRARY), calendar=_CODE
        )

    @property
    def source(self) -> CalendarSource:
        return self._source

    def sessions(self, start: dt.date, end: dt.date) -> tuple[dt.date, ...]:
        _check_date(start)
        _check_date(end)
        if start > end:
            raise ValueError(f"start {start} is after end {end}")
        return tuple(d for d in self._sessions if start <= d <= end)

    def is_session(self, day: dt.date) -> bool:
        return _check_date(day) in self._session_set

    def next_session(self, day: dt.date) -> dt.date:
        _check_date(day)
        for d in self._sessions:
            if d > day:
                return d
        raise CalendarRangeError(f"next session after {day} is outside supported range")

    def week_sessions(self, week: IsoWeek) -> tuple[dt.date, ...]:
        _check_date(week.monday)
        _check_date(week.sunday)
        return self.sessions(week.monday, week.sunday)

    def is_early_close(self, day: dt.date) -> bool:
        return _check_date(day) in self._early
