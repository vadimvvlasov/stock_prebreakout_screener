"""Bar-level quality checks: one ``BarQuality`` status per daily bar.

Nothing is interpolated, filled, sorted or dropped. The checks are small
classes (one per rule) that each report reason codes per row; the
``BarQualityChecker`` runner composes them and decides the status:
``INVALID`` > ``STALE`` > ``VALID``. ``MISSING`` is only used for sessions
that have no bar, reported in a separate list.

Stale run: a bar "repeats" when its OHLC equals the previous bar's, the
previous bar is the directly preceding session, and its volume is 0. A run of
at least ``stale_run_length`` repeating bars marks those bars and the bar they
repeat (the run's first bar) as stale. A stale bar's ``zero_volume`` reason is
dropped, because the stale rule explains it.

Extra reason ``invalid_volume`` (NaN or non-numeric volume) is not in the
issue's list; ``negative_volume`` would be misleading for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

import numpy as np
import pandas as pd

from screener.calendars.protocol import TradingCalendar
from screener.domain.enums import BarQuality

PRICE_COLUMNS = ["Open", "High", "Low", "Close"]
VOLUME_COLUMN = "Volume"
BAR_COLUMNS = [*PRICE_COLUMNS, VOLUME_COLUMN]
DEFAULT_STALE_RUN_LENGTH = 3


class BarReason(StrEnum):
    DUPLICATE_TIMESTAMP = "duplicate_timestamp"
    OUT_OF_ORDER = "out_of_order"
    OFF_CALENDAR = "off_calendar"
    INVALID_OHLC = "invalid_ohlc"
    NEGATIVE_VOLUME = "negative_volume"
    INVALID_VOLUME = "invalid_volume"
    ZERO_VOLUME = "zero_volume"
    STALE = "stale"
    MISSING_SESSION = "missing_session"


class BarQualityError(ValueError):
    """Base class for explicit bar-quality errors."""


class MissingBarColumnsError(BarQualityError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"bars are missing columns {missing}")


class InvalidBarIndexError(BarQualityError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"bar index {reason}")


@dataclass(frozen=True)
class BarQualityConfig:
    stale_run_length: int = DEFAULT_STALE_RUN_LENGTH

    def __post_init__(self) -> None:
        run = self.stale_run_length
        if isinstance(run, bool) or not isinstance(run, int) or run < 2:
            raise ValueError(f"stale_run_length must be an int >= 2, got {run!r}")


@dataclass(frozen=True)
class MissingSession:
    day: date
    status: BarQuality = BarQuality.MISSING
    reason: BarReason = BarReason.MISSING_SESSION


@dataclass(frozen=True)
class BarQualityResult:
    statuses: pd.Series  # BarQuality per input row, input index and order
    reasons: pd.Series  # tuple[BarReason, ...] per input row, same index
    missing_sessions: tuple[MissingSession, ...]


class BarSeries:
    """Validated view of the input bars; computes shared facts once."""

    def __init__(self, bars: pd.DataFrame, calendar: TradingCalendar) -> None:
        self.frame = bars
        self.calendar = calendar
        self.dates: list[date] = [ts.date() for ts in bars.index]
        self.numeric = {
            c: pd.to_numeric(bars[c], errors="coerce").to_numpy(dtype="float64")
            for c in BAR_COLUMNS
        }
        self._session_cache: dict[date, bool] = {}
        self.on_calendar = [self.is_session(d) for d in self.dates]

    def is_session(self, day: date) -> bool:
        if day not in self._session_cache:
            self._session_cache[day] = self.calendar.is_session(day)
        return self._session_cache[day]

    def __len__(self) -> int:
        return len(self.dates)


class BarCheck(Protocol):
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]: ...


def _empty(bars: BarSeries) -> list[set[BarReason]]:
    return [set() for _ in range(len(bars))]


class DuplicateTimestampCheck:
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        out = _empty(bars)
        counts: dict[date, int] = {}
        for d in bars.dates:
            counts[d] = counts.get(d, 0) + 1
        for i, d in enumerate(bars.dates):
            if counts[d] > 1:
                out[i].add(BarReason.DUPLICATE_TIMESTAMP)
        return out


class OutOfOrderCheck:
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        out = _empty(bars)
        latest: date | None = None
        for i, d in enumerate(bars.dates):
            if latest is not None and d < latest:
                out[i].add(BarReason.OUT_OF_ORDER)
            else:
                latest = d
        return out


class OffCalendarCheck:
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        out = _empty(bars)
        for i, ok in enumerate(bars.on_calendar):
            if not ok:
                out[i].add(BarReason.OFF_CALENDAR)
        return out


class OhlcGeometryCheck:
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        o, h, lo, c = (bars.numeric[k] for k in PRICE_COLUMNS)
        prices = np.vstack([o, h, lo, c])
        with np.errstate(invalid="ignore"):
            bad = (
                np.isnan(prices).any(axis=0)
                | (prices <= 0).any(axis=0)
                | (h < np.maximum.reduce([o, c, lo]))
                | (lo > np.minimum.reduce([o, c, h]))
            )
        out = _empty(bars)
        for i in np.flatnonzero(bad):
            out[i].add(BarReason.INVALID_OHLC)
        return out


class VolumeCheck:
    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        out = _empty(bars)
        for i, v in enumerate(bars.numeric[VOLUME_COLUMN]):
            if np.isnan(v):
                out[i].add(BarReason.INVALID_VOLUME)
            elif v < 0:
                out[i].add(BarReason.NEGATIVE_VOLUME)
            elif v == 0:
                out[i].add(BarReason.ZERO_VOLUME)
        return out


class StaleRunCheck:
    def __init__(self, run_length: int) -> None:
        self._run_length = run_length

    def reasons(self, bars: BarSeries) -> list[set[BarReason]]:
        out = _empty(bars)
        run: list[int] = []  # indexes of repeating bars in the current run
        for i in range(1, len(bars)):
            if self._repeats(bars, i):
                run.append(i)
                continue
            self._close(out, run)
            run = []
        self._close(out, run)
        return out

    def _close(self, out: list[set[BarReason]], run: list[int]) -> None:
        if len(run) >= self._run_length:
            for i in [run[0] - 1, *run]:
                out[i].add(BarReason.STALE)

    @staticmethod
    def _repeats(bars: BarSeries, i: int) -> bool:
        prev, cur = bars.dates[i - 1], bars.dates[i]
        if not (bars.on_calendar[i] and bars.on_calendar[i - 1] and prev < cur):
            return False
        if bars.calendar.next_session(prev) != cur:
            return False
        if bars.numeric[VOLUME_COLUMN][i] != 0:
            return False
        return all(bars.numeric[k][i] == bars.numeric[k][i - 1] for k in PRICE_COLUMNS)


class MissingSessionFinder:
    """Sessions between the first and last on-calendar bar date with no bar."""

    def find(self, bars: BarSeries) -> tuple[MissingSession, ...]:
        present = {d for d, ok in zip(bars.dates, bars.on_calendar, strict=True) if ok}
        if not present:
            return ()
        sessions = bars.calendar.sessions(min(present), max(present))
        return tuple(MissingSession(d) for d in sessions if d not in present)


class BarQualityChecker:
    """Runs the checks and applies the precedence INVALID > STALE > VALID."""

    def __init__(
        self,
        calendar: TradingCalendar,
        config: BarQualityConfig | None = None,
        checks: list[BarCheck] | None = None,
    ) -> None:
        self._calendar = calendar
        self._config = config or BarQualityConfig()
        self._checks: list[BarCheck] = (
            checks if checks is not None else self._default_checks()
        )
        self._missing = MissingSessionFinder()

    def _default_checks(self) -> list[BarCheck]:
        return [
            DuplicateTimestampCheck(),
            OutOfOrderCheck(),
            OffCalendarCheck(),
            OhlcGeometryCheck(),
            VolumeCheck(),
            StaleRunCheck(self._config.stale_run_length),
        ]

    def check(self, bars: pd.DataFrame) -> BarQualityResult:
        if len(bars) == 0:
            empty = pd.Series([], index=bars.index.copy(), dtype="object")
            return BarQualityResult(empty, empty.copy(), ())
        self._validate(bars)
        series = BarSeries(bars, self._calendar)
        merged = _empty(series)
        for check in self._checks:
            for row, found in zip(merged, check.reasons(series), strict=True):
                row |= found
        statuses = [self._status(r) for r in merged]
        reasons = [self._ordered(r) for r in merged]
        return BarQualityResult(
            pd.Series(statuses, index=bars.index.copy(), dtype="object"),
            pd.Series(reasons, index=bars.index.copy(), dtype="object"),
            self._missing.find(series),
        )

    @staticmethod
    def _status(reasons: set[BarReason]) -> BarQuality:
        hard = reasons - {BarReason.STALE, BarReason.ZERO_VOLUME}
        if hard:
            return BarQuality.INVALID
        if BarReason.STALE in reasons:
            return BarQuality.STALE
        if BarReason.ZERO_VOLUME in reasons:
            return BarQuality.INVALID
        return BarQuality.VALID

    @staticmethod
    def _ordered(reasons: set[BarReason]) -> tuple[BarReason, ...]:
        if BarReason.STALE in reasons:
            reasons = reasons - {BarReason.ZERO_VOLUME}
        return tuple(r for r in BarReason if r in reasons)

    @staticmethod
    def _validate(bars: pd.DataFrame) -> None:
        missing = [c for c in BAR_COLUMNS if c not in bars.columns]
        if missing:
            raise MissingBarColumnsError(missing)
        if not isinstance(bars.index, pd.DatetimeIndex):
            raise InvalidBarIndexError("is not a DatetimeIndex")
        if bars.index.hasnans:
            raise InvalidBarIndexError("contains NaT")
