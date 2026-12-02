"""Snapshot loader: a verified snapshot becomes a ticker x date panel of arrays.

``load_panel`` verifies the snapshot first (``snapshot_verify.verify``) and refuses
anything that is not ``ok``. It then reads the bars of exactly one adjustment mode
and lays them on the session calendar. Unknown values are ``NaN``: nothing is
interpolated, forward-filled or dropped silently.

Layout read (written by the snapshot build, see #115): bars live at
``bars/<mode>/<SYMBOL>.parquet`` for every snapshot, also single-mode ones. Each
file has a tz-naive daily ``DatetimeIndex`` (ascending, unique) and the columns
``Open, High, Low, Close, Volume``; other columns are ignored.

Small classes, one job each: ``PanelManifestReader`` (strict parsing of the fields
the loader needs), ``ParquetBarSource`` (the default ``BarSource``),
``BarFrameValidator`` (shape of one ticker's frame), ``PanelBuilder`` (places bars
on the calendar). The calendar and the bar source are injected.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd

from screener.calendars.protocol import TradingCalendar
from screener.data.bar_quality import BAR_COLUMNS
from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotError
from screener.data.snapshot_verify import VerifyResult, verify
from screener.domain.enums import AdjustmentMode

FIELDS = ("open", "high", "low", "close", "volume")
BARS_DIR = "bars"
BARS_SUFFIX = ".parquet"


class SnapshotNotVerifiedError(SnapshotError):
    def __init__(self, result: VerifyResult) -> None:
        parts = []
        if result.missing:
            parts.append(f"missing files: {list(result.missing)}")
        if result.extra:
            parts.append(f"extra files: {list(result.extra)}")
        if result.modified:
            parts.append(f"modified files: {list(result.modified)}")
        if not result.snapshot_hash_matches:
            parts.append(
                "snapshot hash mismatch: stored "
                f"{result.stored_snapshot_hash}, computed "
                f"{result.computed_snapshot_hash}"
            )
        super().__init__("snapshot is not verified: " + "; ".join(parts))
        self.result = result


class PanelLoadError(SnapshotError):
    """The snapshot cannot be turned into a panel."""


class CalendarMismatchError(PanelLoadError):
    pass


class AdjustmentModeUnavailableError(PanelLoadError):
    pass


class MissingBarsError(PanelLoadError):
    pass


class BarsFormatError(PanelLoadError):
    """A bars file does not have the documented format."""


class BarOffCalendarError(PanelLoadError):
    pass


class BarSource(Protocol):
    def read(
        self, snapshot_dir: Path, mode: AdjustmentMode, symbol: str
    ) -> pd.DataFrame: ...


class ParquetBarSource:
    """Reads ``bars/<mode>/<SYMBOL>.parquet``."""

    def read(
        self, snapshot_dir: Path, mode: AdjustmentMode, symbol: str
    ) -> pd.DataFrame:
        path = snapshot_dir / BARS_DIR / mode.value / f"{symbol}{BARS_SUFFIX}"
        if not path.is_file():
            raise MissingBarsError(f"{symbol}: no bars file {path.name} for {mode}")
        try:
            return pd.read_parquet(path)
        except Exception as error:
            raise BarsFormatError(f"{symbol}: unreadable bars file: {error}") from error


@dataclass(frozen=True)
class Coverage:
    symbols: tuple[str, ...]
    first: dt.date
    last: dt.date


@dataclass(frozen=True)
class PanelManifest:
    snapshot_id: str
    snapshot_hash: str
    adjustment_modes: tuple[str, ...]
    calendar_source: Mapping[str, Any]
    coverage: Coverage


class PanelManifestReader:
    """Strict reading of the manifest fields the loader needs."""

    def read(self, snapshot_dir: Path) -> PanelManifest:
        data = json.loads((snapshot_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        return PanelManifest(
            snapshot_id=self._text(data, "snapshot_id"),
            snapshot_hash=self._text(data, "snapshot_hash"),
            adjustment_modes=self._modes(data),
            calendar_source=self._calendar(data),
            coverage=self._coverage(data),
        )

    @staticmethod
    def _text(data: Mapping[str, Any], name: str) -> str:
        value = data.get(name)
        if not isinstance(value, str) or not value:
            raise PanelLoadError(f"manifest {name} missing or not a string")
        return value

    @staticmethod
    def _modes(data: Mapping[str, Any]) -> tuple[str, ...]:
        modes = data.get("adjustment_modes")
        if not isinstance(modes, list) or not all(isinstance(m, str) for m in modes):
            raise PanelLoadError("manifest adjustment_modes missing or malformed")
        return tuple(modes)

    @staticmethod
    def _calendar(data: Mapping[str, Any]) -> Mapping[str, Any]:
        source = data.get("calendar_source")
        if not isinstance(source, dict):
            raise PanelLoadError("manifest calendar_source missing or malformed")
        return source

    def _coverage(self, data: Mapping[str, Any]) -> Coverage:
        entries = data.get("coverage")
        if not isinstance(entries, list):
            raise PanelLoadError("manifest coverage missing or malformed")
        if not entries:
            raise PanelLoadError("manifest coverage is empty")
        symbols: list[str] = []
        firsts: list[dt.date] = []
        lasts: list[dt.date] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise PanelLoadError("manifest coverage entry is not an object")
            symbol = entry.get("symbol")
            if not isinstance(symbol, str) or not symbol:
                raise PanelLoadError("manifest coverage entry without symbol")
            symbols.append(symbol)
            firsts.append(self._date(symbol, entry.get("first_date")))
            lasts.append(self._date(symbol, entry.get("last_date")))
        if len(set(symbols)) != len(symbols):
            raise PanelLoadError("manifest coverage lists a symbol twice")
        return Coverage(tuple(sorted(symbols)), min(firsts), max(lasts))

    @staticmethod
    def _date(symbol: str, value: object) -> dt.date:
        try:
            return dt.date.fromisoformat(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as error:
            raise PanelLoadError(f"{symbol}: bad coverage date {value!r}") from error


class BarFrameValidator:
    """Checks the shape of one ticker's frame; returns its dates."""

    def validate(self, symbol: str, frame: pd.DataFrame) -> list[dt.date]:
        missing = [c for c in BAR_COLUMNS if c not in frame.columns]
        if missing:
            raise BarsFormatError(f"{symbol}: missing columns {missing}")
        index = frame.index
        if not isinstance(index, pd.DatetimeIndex):
            raise BarsFormatError(f"{symbol}: index is not a DatetimeIndex")
        if index.tz is not None:
            raise BarsFormatError(f"{symbol}: index is not tz-naive")
        if not index.is_unique:
            raise BarsFormatError(f"{symbol}: duplicate dates")
        if not index.is_monotonic_increasing:
            raise BarsFormatError(f"{symbol}: index is not sorted ascending")
        if (index != index.normalize()).any():
            raise BarsFormatError(f"{symbol}: index is not daily (has a time part)")
        return [ts.date() for ts in index]

    @staticmethod
    def values(symbol: str, frame: pd.DataFrame) -> np.ndarray:
        try:
            return frame[BAR_COLUMNS].to_numpy(dtype="float64", na_value=np.nan)
        except (TypeError, ValueError) as error:
            raise BarsFormatError(f"{symbol}: non-numeric bar values") from error


@dataclass(frozen=True)
class Panel:
    tickers: tuple[str, ...]
    dates: tuple[dt.date, ...]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    mode: AdjustmentMode
    snapshot_id: str
    snapshot_hash: str


class PanelBuilder:
    def __init__(self, source: BarSource, validator: BarFrameValidator | None = None):
        self._source = source
        self._validator = validator or BarFrameValidator()

    def build(
        self,
        snapshot_dir: Path,
        mode: AdjustmentMode,
        manifest: PanelManifest,
        dates: tuple[dt.date, ...],
    ) -> Panel:
        tickers = manifest.coverage.symbols
        column_of = {day: i for i, day in enumerate(dates)}
        grid = np.full((len(BAR_COLUMNS), len(tickers), len(dates)), np.nan)
        for row, symbol in enumerate(tickers):
            frame = self._source.read(snapshot_dir, mode, symbol)
            bar_dates = self._validator.validate(symbol, frame)
            values = self._validator.values(symbol, frame)
            for position, day in enumerate(bar_dates):
                if day not in column_of:
                    raise BarOffCalendarError(
                        f"{symbol}: bar on {day} is not a session of the panel"
                    )
                grid[:, row, column_of[day]] = values[position]
        arrays = {name: grid[k].copy() for k, name in enumerate(FIELDS)}
        return Panel(
            tickers=tickers,
            dates=dates,
            mode=mode,
            snapshot_id=manifest.snapshot_id,
            snapshot_hash=manifest.snapshot_hash,
            **arrays,
        )


def load_panel(
    snapshot_dir: Path,
    mode: AdjustmentMode,
    calendar: TradingCalendar,
    source: BarSource | None = None,
) -> Panel:
    """Load the verified snapshot at ``snapshot_dir`` as a panel of one mode."""
    mode = AdjustmentMode(mode)
    result = verify(snapshot_dir)
    if not result.ok:
        raise SnapshotNotVerifiedError(result)
    manifest = PanelManifestReader().read(snapshot_dir)
    if mode.value not in manifest.adjustment_modes:
        raise AdjustmentModeUnavailableError(
            f"mode {mode.value!r} not in snapshot modes {list(manifest.adjustment_modes)}"
        )
    if dict(calendar.source.as_dict()) != dict(manifest.calendar_source):
        raise CalendarMismatchError(
            f"calendar {calendar.source.as_dict()} differs from snapshot "
            f"{dict(manifest.calendar_source)}"
        )
    coverage = manifest.coverage
    dates = calendar.sessions(coverage.first, coverage.last)
    return PanelBuilder(source or ParquetBarSource()).build(
        snapshot_dir, mode, manifest, dates
    )
