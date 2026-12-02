"""Adapter that stores the raw yfinance daily history of one symbol with provenance.

This is the only module in the project that imports yfinance. Pieces are
kept apart: a fetch function (network, injected), a ``Clock`` (time,
injected), ``validate_symbol`` / ``validate_frame`` (checks) and
``RawHistoryStore`` (disk). ``fetch_yfinance_history`` wires them together.
The frame is stored untouched: nothing is renamed, dropped, filled, rounded
or adjusted. Interpreting ``Close`` and ``Adj Close`` belongs to later tasks.
"""

import hashlib
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Protocol

import pandas as pd
import yfinance
from yfinance.exceptions import (
    YFPricesMissingError,
    YFRateLimitError,
    YFTickerMissingError,
    YFTzMissingError,
)

from screener.universe.nasdaq_trader_download import snapshot_dir_name

PROVIDER = "yfinance"
DEFAULT_ROOT = Path("data/raw/yfinance")
START_DATE = "2000-01-01"
AUTO_ADJUST = False
ACTIONS = True
EXPECTED_COLUMNS = (
    "Open",
    "High",
    "Low",
    "Close",
    "Adj Close",
    "Volume",
    "Dividends",
    "Stock Splits",
)

Clock = Callable[[], datetime]


class FetchFunction(Protocol):
    def __call__(
        self, symbol: str, *, start: str, auto_adjust: bool, actions: bool
    ) -> pd.DataFrame: ...


class YfinanceAdapterError(Exception):
    """Base class for adapter failures. Messages name the symbol."""


class InvalidSymbolError(YfinanceAdapterError):
    def __init__(self, symbol: str) -> None:
        super().__init__(f"invalid symbol: {symbol!r}")
        self.symbol = symbol


class EmptyResultError(YfinanceAdapterError):
    def __init__(self, symbol: str, detail: str | None = None) -> None:
        message = f"{symbol}: yfinance returned no rows"
        if detail:
            message += f": {detail}"
        super().__init__(message)
        self.symbol = symbol


class RateLimitError(YfinanceAdapterError):
    def __init__(self, symbol: str, detail: str | None = None) -> None:
        message = f"{symbol}: yfinance rate limit hit"
        if detail:
            message += f": {detail}"
        super().__init__(message)
        self.symbol = symbol


class FetchError(YfinanceAdapterError):
    def __init__(self, symbol: str, original: BaseException) -> None:
        super().__init__(f"{symbol}: fetch failed: {original}")
        self.symbol = symbol


class MalformedResultError(YfinanceAdapterError):
    def __init__(self, symbol: str, missing: list[str]) -> None:
        super().__init__(f"{symbol}: result is missing columns {missing}")
        self.symbol = symbol
        self.missing = missing


class SnapshotExistsError(YfinanceAdapterError):
    def __init__(self, directory: Path) -> None:
        super().__init__(f"snapshot directory already exists: {directory}")
        self.directory = directory


def validate_symbol(symbol: str) -> str:
    """Return the symbol unchanged if it is safe to use as a file name."""
    if not symbol.strip() or any(bad in symbol for bad in ("/", "\\", "..")):
        raise InvalidSymbolError(symbol)
    return symbol


def validate_frame(symbol: str, frame: pd.DataFrame) -> None:
    if len(frame) == 0:
        raise EmptyResultError(symbol)
    missing = [column for column in EXPECTED_COLUMNS if column not in frame.columns]
    if missing:
        raise MalformedResultError(symbol, missing)


def _is_http_429(error: BaseException) -> bool:
    response = getattr(error, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    return "429" in str(error) or "too many requests" in str(error).lower()


def yfinance_fetch(
    symbol: str, *, start: str, auto_adjust: bool, actions: bool
) -> pd.DataFrame:
    """Default fetch function: a thin wrapper over ``yfinance.Ticker.history``."""
    return yfinance.Ticker(symbol).history(
        start=start, auto_adjust=auto_adjust, actions=actions
    )


def _fetch(symbol: str, fetch: FetchFunction) -> pd.DataFrame:
    try:
        return fetch(symbol, start=START_DATE, auto_adjust=AUTO_ADJUST, actions=ACTIONS)
    except YFRateLimitError as error:
        raise RateLimitError(symbol, str(error)) from error
    except (YFTzMissingError, YFPricesMissingError, YFTickerMissingError) as error:
        raise EmptyResultError(symbol, str(error)) from error
    except Exception as error:
        if _is_http_429(error):
            raise RateLimitError(symbol, str(error)) from error
        raise FetchError(symbol, error) from error


class RawHistoryStore:
    """Writes one symbol's Parquet file and sidecar; leaves nothing behind on failure."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def directory_for(self, moment: datetime) -> Path:
        return self._root / snapshot_dir_name(moment)

    def ensure_absent(self, moment: datetime) -> None:
        directory = self.directory_for(moment)
        if directory.exists():
            raise SnapshotExistsError(directory)

    def write(self, moment: datetime, symbol: str, frame: pd.DataFrame) -> Path:
        directory = self.directory_for(moment)
        self._root.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir()
        except FileExistsError:
            raise SnapshotExistsError(directory) from None
        parquet_path = directory / f"{symbol}.parquet"
        try:
            frame.to_parquet(parquet_path, engine="pyarrow")
            sidecar = self._provenance(moment, symbol, frame, parquet_path)
            Path(f"{parquet_path}.json").write_text(
                json.dumps(sidecar, indent=2), encoding="utf-8"
            )
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return parquet_path

    @staticmethod
    def _provenance(
        moment: datetime, symbol: str, frame: pd.DataFrame, parquet_path: Path
    ) -> dict[str, object]:
        return {
            "provider": PROVIDER,
            "provider_version": version("yfinance"),
            "symbol": symbol,
            "fetched_at": moment.astimezone(UTC).isoformat(),
            "request": {
                "start": START_DATE,
                "auto_adjust": AUTO_ADJUST,
                "actions": ACTIONS,
            },
            "row_count": len(frame),
            "first_date": frame.index.min().isoformat(),
            "last_date": frame.index.max().isoformat(),
            "sha256": hashlib.sha256(parquet_path.read_bytes()).hexdigest(),
        }


def fetch_yfinance_history(
    symbol: str,
    clock: Clock,
    root: Path = DEFAULT_ROOT,
    fetch: FetchFunction = yfinance_fetch,
) -> Path:
    """Fetch full daily history of ``symbol`` and store it; return the Parquet path.

    Everything is validated before anything is written, so a failure leaves
    no output for this run.
    """
    validate_symbol(symbol)
    moment = clock()
    store = RawHistoryStore(root)
    store.ensure_absent(moment)
    frame = _fetch(symbol, fetch)
    validate_frame(symbol, frame)
    return store.write(moment, symbol, frame)
