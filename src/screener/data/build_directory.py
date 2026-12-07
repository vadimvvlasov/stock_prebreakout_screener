"""Build directory producer: the standard input of ``freeze()`` (#21).

Writes one directory from the stored raw fetches, the corporate-actions store
and the fetch log. Layout (all paths relative to the build directory):

- ``bars/<mode>/<SYMBOL>.parquet``: tz-naive daily index, float64 columns
  ``Open, High, Low, Close, Volume``; modes ``raw`` and ``split_adjusted``.
- ``bar_quality/<SYMBOL>.parquet``: one file per symbol that has bars, the same
  tz-naive index and row order as ``bars/raw/<SYMBOL>.parquet`` (no sort, no
  drop), one column ``status`` with ``BarQuality`` values (``valid``,
  ``stale``, ``invalid``) from ``BarQualityChecker.check`` on the raw bars.
  The status is computed on raw bars, so one file covers both adjustment modes.
- ``corporate_actions.parquet``: the whole actions store (``COLUMNS``).
- ``fetch_log.jsonl``: byte-identical copy of the fetch log used.
- ``quality_report.json``: ``QualityReportBuilder`` output on the raw bars.
- ``build_metadata.json``: ``schema_version`` 1, ``provider``, ``source_urls``,
  ``universe_snapshot_id``, ``adjustment_modes``, ``normalization_version``.

Everything is injected (paths, symbols, modes, calendar, window, clock,
metadata); nothing reads ``data/``, the network or the clock on its own. All
data is prepared in memory first, then written to a staging directory that is
renamed atomically, so a failed build leaves no output directory.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from screener.calendars.protocol import TradingCalendar
from screener.data.bar_quality import BAR_COLUMNS, BarQualityChecker, BarQualityResult
from screener.data.corporate_actions import CorporateActionsStore
from screener.data.jump_check import JumpChecker
from screener.data.panel_loader import BARS_DIR, BARS_SUFFIX, BarFrameValidator
from screener.data.quality_report import (
    Clock,
    DuplicateSymbolError,
    QualityReportBuilder,
    TickerQuality,
    render,
)
from screener.data.snapshot_freeze import SourceUrl
from screener.data.split_adjuster import SplitAdjuster
from screener.domain.enums import AdjustmentMode, BarQuality, FetchOutcome

SCHEMA_VERSION = 1
BAR_QUALITY_DIR = "bar_quality"
STATUS_COLUMN = "status"
ACTIONS_FILE = "corporate_actions.parquet"
FETCH_LOG_FILE = "fetch_log.jsonl"
QUALITY_REPORT_FILE = "quality_report.json"
METADATA_FILE = "build_metadata.json"
SUPPORTED_MODES = (AdjustmentMode.RAW, AdjustmentMode.SPLIT_ADJUSTED)


class BuildDirectoryError(ValueError):
    pass


class UnsupportedModeError(BuildDirectoryError):
    def __init__(self, mode: object) -> None:
        super().__init__(f"adjustment mode {mode!r} cannot be built (issue #222)")


class RawFileError(BuildDirectoryError):
    def __init__(self, symbol: str, detail: str) -> None:
        super().__init__(f"{symbol}: raw file problem: {detail}")


class NoBarsError(BuildDirectoryError):
    def __init__(self) -> None:
        super().__init__("no symbol has bars: nothing to build")


class OutputExistsError(BuildDirectoryError):
    def __init__(self, path: Path) -> None:
        super().__init__(f"output directory {path} exists and is not empty")


class InvalidMetadataError(BuildDirectoryError):
    def __init__(self, name: str) -> None:
        super().__init__(f"build metadata field {name!r} is missing or blank")


@dataclass(frozen=True)
class BuildMetadata:
    provider_name: str
    provider_version: str
    source_urls: Sequence[SourceUrl]
    universe_snapshot_id: str
    normalization_version: str

    def validate(self) -> None:
        for name in (
            "provider_name",
            "provider_version",
            "universe_snapshot_id",
            "normalization_version",
        ):
            if not getattr(self, name).strip():
                raise InvalidMetadataError(name)


@dataclass(frozen=True)
class BuildInputs:
    fetch_log_path: Path
    actions_path: Path
    output_dir: Path
    modes: Sequence[AdjustmentMode]
    calendar: TradingCalendar
    start: date
    end: date
    clock: Clock
    metadata: BuildMetadata
    symbols: Sequence[str] | None = None  # default: symbols whose latest line is ok


class FetchLogIndex:
    """Latest valid fetch-log line per symbol; ``ok`` lines carry the raw path."""

    def __init__(self, lines: Sequence[str]) -> None:
        self._latest: dict[str, tuple[FetchOutcome, str | None]] = {}
        for line in lines:
            parsed = self._parse(line)
            if parsed is not None:
                self._latest[parsed[0]] = parsed[1:]

    @staticmethod
    def _parse(line: str) -> tuple[str, FetchOutcome, str | None] | None:
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict) or not isinstance(raw.get("symbol"), str):
                return None
            path = raw.get("path")
            return (
                raw["symbol"],
                FetchOutcome(raw.get("status")),
                path if isinstance(path, str) else None,
            )
        except ValueError:
            return None

    def ok_symbols(self) -> list[str]:
        return sorted(
            s for s, (status, _) in self._latest.items() if status is FetchOutcome.OK
        )

    def raw_path(self, symbol: str) -> Path | None:
        """Raw file of the latest line if it is ``ok``; None if failed/unknown."""
        status, path = self._latest.get(symbol, (None, None))
        if status is not FetchOutcome.OK:
            return None
        if path is None:
            raise RawFileError(symbol, "ok log line has no path")
        return Path(path)


class RawBarsReader:
    """Reads one raw file as OHLCV float64 with a tz-naive index."""

    def __init__(self, validator: BarFrameValidator | None = None) -> None:
        self._validator = validator or BarFrameValidator()

    def read(self, symbol: str, path: Path) -> pd.DataFrame:
        if not path.is_file():
            raise RawFileError(symbol, f"{path} is missing")
        try:
            frame = pd.read_parquet(path, engine="pyarrow")
        except Exception as error:
            raise RawFileError(symbol, f"unreadable ({error})") from error
        if isinstance(frame.index, pd.DatetimeIndex) and frame.index.tz is not None:
            frame.index = frame.index.tz_localize(None)  # keeps the calendar date
        self._validator.validate(symbol, frame)  # names the symbol
        bars = frame[BAR_COLUMNS].astype("float64")
        bars.index.name = None
        return bars


class BarsWriter:
    def write(self, root: Path, mode: AdjustmentMode, symbol: str, bars: pd.DataFrame):
        directory = root / BARS_DIR / mode.value
        directory.mkdir(parents=True, exist_ok=True)
        bars[BAR_COLUMNS].to_parquet(
            directory / f"{symbol}{BARS_SUFFIX}", engine="pyarrow"
        )


class BarQualityWriter:
    def write(self, root: Path, symbol: str, statuses: pd.Series) -> None:
        directory = root / BAR_QUALITY_DIR
        directory.mkdir(parents=True, exist_ok=True)
        values = [BarQuality(v).value for v in statuses]
        frame = pd.DataFrame(
            {STATUS_COLUMN: pd.Series(values, index=statuses.index, dtype="string")}
        )
        frame.to_parquet(directory / f"{symbol}{BARS_SUFFIX}", engine="pyarrow")


class ActionsWriter:
    def write(self, root: Path, actions: pd.DataFrame) -> None:
        actions.to_parquet(root / ACTIONS_FILE, engine="pyarrow", index=False)


class MetadataWriter:
    def write(
        self, root: Path, metadata: BuildMetadata, modes: Sequence[AdjustmentMode]
    ) -> None:
        document: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "provider": {
                "name": metadata.provider_name,
                "version": metadata.provider_version,
            },
            "source_urls": [
                {"url": u.url, "retrieved_at": u.retrieved_at}
                for u in metadata.source_urls
            ],
            "universe_snapshot_id": metadata.universe_snapshot_id,
            "adjustment_modes": [m.value for m in modes],
            "normalization_version": metadata.normalization_version,
        }
        text = json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n"
        (root / METADATA_FILE).write_text(text, encoding="utf-8", newline="")


class StagedDirectory:
    """Writes into a sibling staging directory, then renames it atomically."""

    def __init__(self, output: Path) -> None:
        self._output = output

    def check_free(self) -> None:
        if self._output.exists() and (
            not self._output.is_dir() or any(self._output.iterdir())
        ):
            raise OutputExistsError(self._output)

    def commit(self, write) -> None:
        self.check_free()
        self._output.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(
            tempfile.mkdtemp(dir=self._output.parent, prefix=f".{self._output.name}.")
        )
        try:
            write(staging)
            if self._output.exists():
                self._output.rmdir()  # empty, checked above
            staging.rename(self._output)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise


class BuildDirectoryProducer:
    def __init__(
        self,
        reader: RawBarsReader | None = None,
        adjuster: SplitAdjuster | None = None,
        jump_checker: JumpChecker | None = None,
        bars_writer: BarsWriter | None = None,
        quality_writer: BarQualityWriter | None = None,
        actions_writer: ActionsWriter | None = None,
        metadata_writer: MetadataWriter | None = None,
    ) -> None:
        self._reader = reader or RawBarsReader()
        self._adjuster = adjuster or SplitAdjuster()
        self._jumps = jump_checker or JumpChecker()
        self._bars_writer = bars_writer or BarsWriter()
        self._quality_writer = quality_writer or BarQualityWriter()
        self._actions_writer = actions_writer or ActionsWriter()
        self._metadata_writer = metadata_writer or MetadataWriter()

    def build(self, inputs: BuildInputs) -> Path:
        modes = self._modes(inputs.modes)
        inputs.metadata.validate()
        staged = StagedDirectory(inputs.output_dir)
        staged.check_free()
        log_bytes = (
            inputs.fetch_log_path.read_bytes()
            if inputs.fetch_log_path.exists()
            else b""
        )
        lines = log_bytes.decode("utf-8", errors="replace").split("\n")
        index = FetchLogIndex(lines)
        symbols = self._symbols(inputs.symbols, index)
        actions = CorporateActionsStore(inputs.actions_path).read()
        raw = self._read_raw(symbols, index)
        if not raw:
            raise NoBarsError()
        per_mode = {m: self._bars_for(m, raw, actions) for m in modes}
        checker = BarQualityChecker(inputs.calendar)
        results = {s: checker.check(f) for s, f in raw.items()}
        report = self._report(inputs, raw, results, actions, symbols, lines)

        def write(root: Path) -> None:
            for mode, frames in per_mode.items():
                for symbol, frame in frames.items():
                    self._bars_writer.write(root, mode, symbol, frame)
            for symbol, result in results.items():
                self._quality_writer.write(root, symbol, result.statuses)
            self._actions_writer.write(root, actions)
            (root / FETCH_LOG_FILE).write_bytes(log_bytes)
            (root / QUALITY_REPORT_FILE).write_text(
                render(report), encoding="utf-8", newline=""
            )
            self._metadata_writer.write(root, inputs.metadata, modes)

        staged.commit(write)
        return inputs.output_dir

    @staticmethod
    def _modes(modes: Sequence[AdjustmentMode]) -> list[AdjustmentMode]:
        result = [AdjustmentMode(m) for m in modes]
        if not result:
            raise BuildDirectoryError("no adjustment modes requested")
        for mode in result:
            if mode not in SUPPORTED_MODES:
                raise UnsupportedModeError(mode)
        if len(set(result)) != len(result):
            raise BuildDirectoryError("duplicate adjustment modes")
        return result

    @staticmethod
    def _symbols(requested: Sequence[str] | None, index: FetchLogIndex) -> list[str]:
        if requested is None:
            return index.ok_symbols()
        seen: set[str] = set()
        for symbol in requested:
            if symbol in seen:
                raise DuplicateSymbolError(symbol, "requested symbols")
            seen.add(symbol)
        return list(requested)

    def _read_raw(
        self, symbols: Sequence[str], index: FetchLogIndex
    ) -> dict[str, pd.DataFrame]:
        raw: dict[str, pd.DataFrame] = {}
        for symbol in symbols:
            path = index.raw_path(symbol)
            if path is not None:
                raw[symbol] = self._reader.read(symbol, path)
        return raw

    def _bars_for(
        self, mode: AdjustmentMode, raw: dict[str, pd.DataFrame], actions: pd.DataFrame
    ) -> dict[str, pd.DataFrame]:
        if mode is AdjustmentMode.RAW:
            return raw
        return {
            s: self._adjuster.adjust(s, frame, actions).frame[BAR_COLUMNS]
            for s, frame in raw.items()
        }

    def _report(
        self,
        inputs: BuildInputs,
        raw: dict[str, pd.DataFrame],
        results: dict[str, BarQualityResult],
        actions: pd.DataFrame,
        symbols: Sequence[str],
        lines: Sequence[str],
    ) -> dict[str, Any]:
        tickers = [
            TickerQuality(s, results[s], self._jumps.check(s, f, actions))
            for s, f in raw.items()
        ]
        builder = QualityReportBuilder(inputs.calendar, inputs.clock)
        return builder.build(inputs.start, inputs.end, tickers, lines, symbols)


def build_directory(inputs: BuildInputs) -> Path:
    """Write the standard build directory; return ``inputs.output_dir``."""
    return BuildDirectoryProducer().build(inputs)
