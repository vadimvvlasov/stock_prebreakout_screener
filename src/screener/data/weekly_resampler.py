"""Completed-only weekly OHLCV bars from a daily panel.

A week is emitted only when its last calendar session is on or before ``as_of``.
A ticker-week is complete only when every calendar session of that week has a
full bar; otherwise all its values are NaN. Nothing is skipped, filled or
partially aggregated. Domain logic only: no I/O, no clock.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

from screener.calendars.protocol import IsoWeek, TradingCalendar
from screener.data.panel_loader import FIELDS, Panel
from screener.domain.enums import AdjustmentMode


class OffCalendarDateError(ValueError):
    """A panel date is not a session of the calendar."""


@dataclass(frozen=True)
class WeeklyPanel:
    tickers: tuple[str, ...]
    weeks: tuple[IsoWeek, ...]
    week_end: tuple[dt.date, ...]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    complete: np.ndarray
    mode: AdjustmentMode
    snapshot_id: str
    snapshot_hash: str


@dataclass(frozen=True)
class WeekSessions:
    week: IsoWeek
    sessions: tuple[dt.date, ...]

    @property
    def end(self) -> dt.date:
        return self.sessions[-1]


class CompletedWeekSelector:
    """Which ISO weeks are finished at ``as_of``, starting at the first panel week."""

    def __init__(self, calendar: TradingCalendar):
        self._calendar = calendar

    def select(self, first_day: dt.date, as_of: dt.date) -> tuple[WeekSessions, ...]:
        self._calendar.is_session(as_of)  # raises CalendarRangeError when unsupported
        iso = first_day.isocalendar()
        monday = IsoWeek(iso.year, iso.week).monday
        selected: list[WeekSessions] = []
        while monday <= as_of:
            week_iso = monday.isocalendar()
            week = IsoWeek(week_iso.year, week_iso.week)
            sessions = self._calendar.week_sessions(week)
            if sessions and sessions[-1] <= as_of:
                selected.append(WeekSessions(week, sessions))
            monday += dt.timedelta(days=7)
        return tuple(selected)


class WeekAggregator:
    """Aggregates one ticker-week; returns None when the week is incomplete."""

    def aggregate(
        self, bars: dict[str, np.ndarray]
    ) -> tuple[float, float, float, float, float] | None:
        stacked = np.stack([bars[name] for name in FIELDS])
        if np.isnan(stacked).any():
            return None
        return (
            float(bars["open"][0]),
            float(bars["high"].max()),
            float(bars["low"].min()),
            float(bars["close"][-1]),
            float(bars["volume"].sum()),
        )


def _check_on_calendar(panel: Panel, calendar: TradingCalendar) -> None:
    for day in panel.dates:
        if not calendar.is_session(day):
            raise OffCalendarDateError(f"panel date {day} is not a calendar session")


def resample_weekly(
    panel: Panel,
    calendar: TradingCalendar,
    as_of: dt.date,
    aggregator: WeekAggregator | None = None,
) -> WeeklyPanel:
    aggregator = aggregator or WeekAggregator()
    _check_on_calendar(panel, calendar)
    if panel.dates and panel.tickers:
        weeks = CompletedWeekSelector(calendar).select(min(panel.dates), as_of)
    else:
        calendar.is_session(as_of)
        weeks = ()
    shape = (len(panel.tickers), len(weeks))
    out = {name: np.full(shape, np.nan) for name in FIELDS}
    complete = np.zeros(shape, dtype=bool)
    column_of = {day: i for i, day in enumerate(panel.dates)}
    source = {name: getattr(panel, name) for name in FIELDS}
    for w, week in enumerate(weeks):
        columns = [column_of.get(day) for day in week.sessions]
        if any(c is None for c in columns):
            continue  # a calendar session absent from the panel: incomplete for all
        for t in range(len(panel.tickers)):
            bars = {name: source[name][t, columns] for name in FIELDS}
            values = aggregator.aggregate(bars)
            if values is None:
                continue
            for name, value in zip(FIELDS, values, strict=True):
                out[name][t, w] = value
            complete[t, w] = True
    return WeeklyPanel(
        tickers=panel.tickers,
        weeks=tuple(w.week for w in weeks),
        week_end=tuple(w.end for w in weeks),
        complete=complete,
        mode=panel.mode,
        snapshot_id=panel.snapshot_id,
        snapshot_hash=panel.snapshot_hash,
        **out,
    )
