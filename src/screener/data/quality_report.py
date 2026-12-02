"""Quality report builder: one ``quality_report.json`` from the data checks.

The builder is pure: the clock and the fetch-log lines are injected, nothing is
read or written inside it. ``FetchLogReader`` (reads the log file) and
``ReportWriter`` (atomic write) are separate small classes.

Parts, one responsibility each: ``CoverageCalculator`` (sessions per ticker),
``FetchStatusReducer`` (latest fetch-log line per symbol), ``WarningCollector``
(unexplained jumps), ``ReportRenderer`` (stable JSON text), ``ReportWriter``.

JSON structure, ``schema_version`` 1 (top-level keys in this order):

- ``schema_version`` (int): structure version, ``1``.
- ``generated_at`` (str): UTC ISO 8601 time from the injected clock.
- ``calendar`` (object): ``CalendarSource.as_dict()``: ``name``, ``version``,
  ``calendar`` (all str).
- ``window`` (object): ``start``, ``end`` (str, ISO dates, inclusive); the
  sessions that are expected to have bars.
- ``summary`` (object):
  - ``total_tickers`` (int): entries in ``tickers``.
  - ``ok_tickers`` (int): tickers whose latest fetch line is ``ok``.
  - ``failed_tickers`` (int): tickers whose latest fetch line is ``failed``.
  - ``not_fetched_tickers`` (int): tickers with no valid fetch-log line.
  - ``corrupt_log_lines`` (int): skipped fetch-log lines (not JSON, not an
    object, no string ``symbol``, or ``status`` not ``ok``/``failed``).
  - ``status_counts`` (object): ``BarQuality`` value -> int, summed over all
    tickers, keys in enum declaration order.
- ``tickers`` (list of object, sorted by ``symbol``): every symbol that has
  check results, was requested or has a valid fetch-log line:
  - ``symbol`` (str).
  - ``fetch_status`` (str): ``ok``, ``failed`` or ``not_fetched``.
  - ``first_date``, ``last_date`` (str or null): ISO date of the first/last bar
    (all bars, also outside the window); null without bars.
  - ``expected_sessions`` (int): sessions in the window.
  - ``present_sessions`` (int): distinct window sessions that have a bar.
  - ``missing_sessions`` (int): ``MissingSession`` count.
  - ``unresolved_jump_count`` (int): unexplained jumps of this ticker.
  - ``status_counts`` (object): one key per ``BarQuality`` value, enum order;
    ``missing`` equals ``missing_sessions``.
- ``failed_tickers`` (list of object, sorted by ``symbol``): ``symbol`` (str),
  ``reason`` (str or null), ``error`` (str or null; exception class name),
  ``attempts`` (int or null), ``logged_at`` (str or null).
- ``corporate_action_warnings`` (list of object, sorted by ``symbol`` then
  ``day``): unexplained jumps: ``symbol`` (str), ``day`` (str, ISO date),
  ``previous_day`` (str, ISO date), ``close_return`` (float).

Output is deterministic: ``indent=2``, trailing newline, no NaN.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from screener.calendars.protocol import TradingCalendar
from screener.data.bar_quality import BarQualityResult
from screener.data.jump_check import JumpFinding
from screener.domain.enums import BarQuality, FetchOutcome

SCHEMA_VERSION = 1
NOT_FETCHED = "not_fetched"

Clock = Callable[[], datetime]
Report = dict[str, Any]


class QualityReportError(ValueError):
    """Base class for explicit quality-report errors."""


class DuplicateSymbolError(QualityReportError):
    def __init__(self, symbol: str, where: str) -> None:
        super().__init__(f"duplicate symbol {symbol!r} in {where}")


class NaiveClockError(QualityReportError):
    def __init__(self) -> None:
        super().__init__("clock must return a timezone-aware datetime")


@dataclass(frozen=True)
class TickerQuality:
    """Check results of one ticker. Bar dates come from the result's index."""

    symbol: str
    result: BarQualityResult
    jumps: Sequence[JumpFinding] = field(default_factory=tuple)


@dataclass(frozen=True)
class Coverage:
    first_date: date | None
    last_date: date | None
    expected: int
    present: int
    missing: int
    status_counts: dict[str, int]


@dataclass(frozen=True)
class FetchRecord:
    symbol: str
    status: FetchOutcome
    reason: str | None
    error: str | None
    attempts: int | None
    logged_at: str | None


def empty_status_counts() -> dict[str, int]:
    return {status.value: 0 for status in BarQuality}


class CoverageCalculator:
    def __init__(self, calendar: TradingCalendar, start: date, end: date) -> None:
        self._sessions = frozenset(calendar.sessions(start, end))

    def calculate(self, result: BarQualityResult | None) -> Coverage:
        counts = empty_status_counts()
        expected = len(self._sessions)
        missing = 0 if result is None else len(result.missing_sessions)
        counts[BarQuality.MISSING.value] = missing
        if result is None or len(result.statuses) == 0:
            return Coverage(None, None, expected, 0, missing, counts)
        days = [ts.date() for ts in result.statuses.index]
        for status in result.statuses:
            counts[BarQuality(status).value] += 1
        present = len(self._sessions.intersection(days))
        return Coverage(min(days), max(days), expected, present, missing, counts)


class FetchStatusReducer:
    """Latest valid fetch-log line per symbol wins. Parsing as ``FetchLog``."""

    def reduce(self, lines: Iterable[str]) -> tuple[dict[str, FetchRecord], int]:
        latest: dict[str, FetchRecord] = {}
        corrupt = 0
        for line in lines:
            if not line.strip():
                continue
            record = self._parse(line)
            if record is None:
                corrupt += 1
            else:
                latest[record.symbol] = record
        return latest, corrupt

    @staticmethod
    def _parse(line: str) -> FetchRecord | None:
        try:
            raw = json.loads(line)
        except ValueError:
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("symbol"), str):
            return None
        try:
            status = FetchOutcome(raw.get("status"))
        except ValueError:
            return None
        attempts = raw.get("attempts")
        if isinstance(attempts, bool) or not isinstance(attempts, int):
            attempts = None
        return FetchRecord(
            raw["symbol"],
            status,
            _text(raw.get("reason")),
            _text(raw.get("error")),
            attempts,
            _text(raw.get("logged_at")),
        )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


class WarningCollector:
    """Unexplained jumps as corporate-action warnings."""

    def collect(self, tickers: Iterable[TickerQuality]) -> list[Report]:
        found = [
            (t.symbol, jump) for t in tickers for jump in t.jumps if not jump.explained
        ]
        found.sort(key=lambda item: (item[0], item[1].day))
        return [
            {
                "symbol": symbol,
                "day": jump.day.isoformat(),
                "previous_day": jump.previous_day.isoformat(),
                "close_return": jump.close_return,
            }
            for symbol, jump in found
        ]

    @staticmethod
    def count(ticker: TickerQuality) -> int:
        return sum(1 for jump in ticker.jumps if not jump.explained)


class QualityReportBuilder:
    def __init__(self, calendar: TradingCalendar, clock: Clock) -> None:
        self._calendar = calendar
        self._clock = clock
        self._reducer = FetchStatusReducer()
        self._warnings = WarningCollector()

    def build(
        self,
        start: date,
        end: date,
        tickers: Sequence[TickerQuality],
        fetch_log_lines: Iterable[str],
        requested_symbols: Iterable[str] = (),
    ) -> Report:
        by_symbol = self._index(tickers)
        requested = self._unique(requested_symbols)
        fetches, corrupt = self._reducer.reduce(fetch_log_lines)
        failed = sorted(
            s for s, r in fetches.items() if r.status is FetchOutcome.FAILED
        )
        symbols = sorted({*by_symbol, *requested, *fetches})
        coverage = CoverageCalculator(self._calendar, start, end)
        entries = [
            self._entry(s, by_symbol.get(s), coverage, fetches.get(s)) for s in symbols
        ]
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": self._now(),
            "calendar": self._calendar.source.as_dict(),
            "window": {"start": start.isoformat(), "end": end.isoformat()},
            "summary": self._summary(entries, corrupt),
            "tickers": entries,
            "failed_tickers": [self._failed(fetches[s]) for s in failed],
            "corporate_action_warnings": self._warnings.collect(tickers),
        }

    def _entry(
        self,
        symbol: str,
        ticker: TickerQuality | None,
        coverage: CoverageCalculator,
        fetch: FetchRecord | None,
    ) -> Report:
        cov = coverage.calculate(None if ticker is None else ticker.result)
        return {
            "symbol": symbol,
            "fetch_status": NOT_FETCHED if fetch is None else fetch.status.value,
            "first_date": _iso(cov.first_date),
            "last_date": _iso(cov.last_date),
            "expected_sessions": cov.expected,
            "present_sessions": cov.present,
            "missing_sessions": cov.missing,
            "unresolved_jump_count": (
                0 if ticker is None else self._warnings.count(ticker)
            ),
            "status_counts": cov.status_counts,
        }

    @staticmethod
    def _failed(record: FetchRecord) -> Report:
        return {
            "symbol": record.symbol,
            "reason": record.reason,
            "error": record.error,
            "attempts": record.attempts,
            "logged_at": record.logged_at,
        }

    @staticmethod
    def _summary(entries: list[Report], corrupt: int) -> Report:
        totals = empty_status_counts()
        for entry in entries:
            for key, value in entry["status_counts"].items():
                totals[key] += value

        def count(status: str) -> int:
            return sum(1 for e in entries if e["fetch_status"] == status)

        return {
            "total_tickers": len(entries),
            "ok_tickers": count(FetchOutcome.OK.value),
            "failed_tickers": count(FetchOutcome.FAILED.value),
            "not_fetched_tickers": count(NOT_FETCHED),
            "corrupt_log_lines": corrupt,
            "status_counts": totals,
        }

    def _now(self) -> str:
        moment = self._clock()
        if moment.tzinfo is None:
            raise NaiveClockError()
        return moment.astimezone(UTC).isoformat()

    @staticmethod
    def _index(tickers: Sequence[TickerQuality]) -> dict[str, TickerQuality]:
        out: dict[str, TickerQuality] = {}
        for ticker in tickers:
            if ticker.symbol in out:
                raise DuplicateSymbolError(ticker.symbol, "ticker results")
            out[ticker.symbol] = ticker
        return out

    @staticmethod
    def _unique(symbols: Iterable[str]) -> set[str]:
        seen: set[str] = set()
        for symbol in symbols:
            if symbol in seen:
                raise DuplicateSymbolError(symbol, "requested symbols")
            seen.add(symbol)
        return seen


def _iso(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


class FetchLogReader:
    """Reads fetch-log lines from a file; a missing file has no lines."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def lines(self) -> list[str]:
        if not self._path.exists():
            return []
        return self._path.read_text(encoding="utf-8", errors="replace").split("\n")


def render(report: Mapping[str, Any]) -> str:
    """Stable JSON text: ``indent=2``, trailing newline, NaN is an error."""
    return json.dumps(report, indent=2, allow_nan=False) + "\n"


def write(report: Mapping[str, Any], path: Path) -> None:
    """Write the report atomically (temp file in the same folder, then rename)."""
    text = render(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
