"""Load two stored raw fetches of one ticker and report revised bars.

Layout: ``<root>/<timestamp>/<SYMBOL>.parquet`` written by ``RawHistoryStore``,
the directory name comes from ``snapshot_dir_name``. Both fetches are read as
stored (Open, High, Low, Close, Volume; no split or dividend adjustment, no
``Adj Close``) so the comparison in ``RevisionChecker`` is raw against raw.
Path resolution and reading live in ``RawFetchReader``; the comparison stays
in ``RevisionChecker``.
"""

from datetime import datetime
from pathlib import Path

import pandas as pd

from screener.data.build_directory import RawBarsReader, RawFileError
from screener.data.panel_loader import BarsFormatError
from screener.data.revision_check import RevisedBar, RevisionChecker, RevisionConfig
from screener.data.yfinance_adapter import validate_symbol
from screener.universe.nasdaq_trader_download import snapshot_dir_name

DEFAULT_ROOT = Path("data/raw/yfinance")


class RevisionLoadError(ValueError):
    """Base class for explicit revision-loader errors."""


class FetchNotFoundError(RevisionLoadError):
    def __init__(self, symbol: str, timestamp: str, path: Path) -> None:
        super().__init__(f"{symbol}: no fetch at {timestamp}: {path} is missing")
        self.symbol = symbol
        self.timestamp = timestamp
        self.path = path


class UnreadableFetchError(RevisionLoadError):
    def __init__(self, symbol: str, path: Path, detail: str) -> None:
        super().__init__(f"{symbol}: cannot read {path}: {detail}")
        self.symbol = symbol
        self.path = path


class NaiveDatetimeError(RevisionLoadError):
    def __init__(self, which: str, value: datetime) -> None:
        super().__init__(f"{which} must be timezone-aware, got {value!r}")


class FetchOrderError(RevisionLoadError):
    def __init__(self, earlier: datetime, later: datetime) -> None:
        super().__init__(f"earlier ({earlier!r}) must be before later ({later!r})")


class RawFetchReader:
    """Resolves and reads one symbol's raw file for one fetch timestamp."""

    def __init__(self, root: Path, reader: RawBarsReader | None = None) -> None:
        self._root = root
        self._reader = reader or RawBarsReader()

    def path_for(self, symbol: str, moment: datetime) -> Path:
        return self._root / snapshot_dir_name(moment) / f"{symbol}.parquet"

    def read(self, symbol: str, moment: datetime) -> pd.DataFrame:
        path = self.path_for(symbol, moment)
        if not path.is_file():
            raise FetchNotFoundError(symbol, snapshot_dir_name(moment), path)
        try:
            return self._reader.read(symbol, path)
        except (RawFileError, BarsFormatError) as error:
            raise UnreadableFetchError(symbol, path, str(error)) from error


def load_revisions(
    symbol: str,
    earlier: datetime,
    later: datetime,
    root: Path = DEFAULT_ROOT,
    config: RevisionConfig | None = None,
) -> list[RevisedBar]:
    """Bars of ``symbol`` that differ between the raw fetches at the two moments."""
    validate_symbol(symbol)
    for which, moment in (("earlier", earlier), ("later", later)):
        if moment.tzinfo is None or moment.utcoffset() is None:
            raise NaiveDatetimeError(which, moment)
    if snapshot_dir_name(earlier) >= snapshot_dir_name(later):
        raise FetchOrderError(earlier, later)
    fetches = RawFetchReader(root)
    return RevisionChecker(config).check(
        fetches.read(symbol, earlier), fetches.read(symbol, later)
    )
