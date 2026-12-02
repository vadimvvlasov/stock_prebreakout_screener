"""Trading-calendar interface and its value types. No third-party imports."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

SUPPORTED_START = dt.date(2000, 1, 1)
SUPPORTED_END = dt.date(2030, 12, 31)


class CalendarRangeError(ValueError):
    """A date or range lies outside the supported calendar range."""


@dataclass(frozen=True)
class IsoWeek:
    """An ISO-8601 week: week-year and week number (Monday to Sunday)."""

    year: int
    week: int

    def __post_init__(self) -> None:
        try:
            dt.date.fromisocalendar(self.year, self.week, 1)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"invalid ISO week: {self.year}-W{self.week}") from exc

    @property
    def monday(self) -> dt.date:
        return dt.date.fromisocalendar(self.year, self.week, 1)

    @property
    def sunday(self) -> dt.date:
        return dt.date.fromisocalendar(self.year, self.week, 7)


@dataclass(frozen=True)
class CalendarSource:
    """Which calendar implementation, version and exchange produced the dates."""

    name: str
    version: str
    calendar: str

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "version": self.version, "calendar": self.calendar}


@runtime_checkable
class TradingCalendar(Protocol):
    """Trading days from one place. Dates are plain `datetime.date`."""

    @property
    def source(self) -> CalendarSource: ...

    def sessions(self, start: dt.date, end: dt.date) -> tuple[dt.date, ...]: ...

    def is_session(self, day: dt.date) -> bool: ...

    def next_session(self, day: dt.date) -> dt.date: ...

    def week_sessions(self, week: IsoWeek) -> tuple[dt.date, ...]: ...

    def is_early_close(self, day: dt.date) -> bool: ...
