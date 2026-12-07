"""Wiring of the ``data fetch-history`` command (#102).

Symbol readers, a clock that never repeats a second, and the function that
runs ``fetch_batch`` with the yfinance adapter. Sleep, clock and the provider
fetch function are injected; nothing here touches the network by itself.
"""

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from screener.data.batch_fetcher import (
    BatchConfig,
    BatchResult,
    Clock,
    Sleep,
    fetch_batch,
)
from screener.data.yfinance_adapter import FetchFunction, fetch_yfinance_history

ELIGIBILITY_FILE = "eligibility.parquet"
INCLUDE = "include"


class SymbolInputError(Exception):
    """The symbol input is missing, unreadable or empty."""


def read_symbols_file(path: Path) -> list[str]:
    """One symbol per line; blank lines and ``#`` lines ignored, spaces trimmed."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise SymbolInputError(f"cannot read symbols file {path}: {error}") from error
    symbols = [line.strip() for line in text.splitlines()]
    return _non_empty([s for s in symbols if s and not s.startswith("#")], path)


def read_snapshot_symbols(directory: Path) -> list[str]:
    """Symbols with decision ``include`` in ``eligibility.parquet``, file order."""
    path = directory / ELIGIBILITY_FILE
    try:
        frame = pd.read_parquet(path)
    except Exception as error:
        raise SymbolInputError(f"cannot read {path}: {error}") from error
    if not {"symbol", "decision"} <= set(frame.columns):
        raise SymbolInputError(f"{path} has no symbol and decision columns")
    included = frame.loc[frame["decision"].astype(str) == INCLUDE, "symbol"]
    return _non_empty([str(s).strip() for s in included], path)


def _non_empty(symbols: list[str], source: Path) -> list[str]:
    if not symbols:
        raise SymbolInputError(f"no symbols in {source}")
    return symbols


class UniqueSecondClock:
    """Wraps a clock so no two calls return the same second.

    The adapter names its per-run directory by timestamp to the second, so a
    repeated second would collide. A repeat is moved one second past the
    previous value.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last: datetime | None = None

    def __call__(self) -> datetime:
        moment = self._clock().replace(microsecond=0)
        if self._last is not None and moment <= self._last:
            moment = self._last + timedelta(seconds=1)
        self._last = moment
        return moment


def run_fetch_history(
    symbols: list[str],
    root: Path,
    log_path: Path,
    sleep: Sleep,
    clock: Clock,
    fetch: FetchFunction,
    config: BatchConfig | None = None,
) -> BatchResult:
    """Run the resumable batch with the yfinance adapter over ``symbols``."""
    unique_clock = UniqueSecondClock(clock)

    def fetch_symbol(symbol: str) -> Path:
        return fetch_yfinance_history(symbol, unique_clock, root, fetch)

    return fetch_batch(
        symbols, fetch_symbol, log_path, sleep, clock, config or BatchConfig()
    )
