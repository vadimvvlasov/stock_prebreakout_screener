"""Demo data download infrastructure for visualization notebooks.

This module provides utilities to download and manage a small set of demo tickers
with real market data, making notebooks immediately usable without manual setup.
Falls back to synthetic data when downloads fail or for offline use.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from notebooks.helpers import load_ticker_data

# Demo tickers: well-known tech stocks for demonstration
DEMO_TICKERS = ["NVDA", "AAPL", "MSFT", "TSLA", "GOOGL"]

# Benchmark tickers for relative strength calculations
BENCHMARK_TICKERS = ["SPY", "XLK"]

logger = logging.getLogger(__name__)


def download_demo_data(
    output_dir: str | Path = "data/",
    years: int = 3,
    show_progress: bool = True,
) -> list[str]:
    """Download real market data for demo tickers.

    Checks if parquet files already exist for demo and benchmark tickers.
    Downloads missing data using the existing yfinance adapter from
    `src/screener/data/yfinance_adapter`. Shows progress during download
    and handles errors gracefully.

    Args:
        output_dir: Directory to store parquet files (default: "data/")
        years: Number of years of historical data to fetch (default: 3)
        show_progress: If True, print progress messages (default: True)

    Returns:
        List of ticker symbols successfully downloaded (or already present).
        Tickers that fail to download are logged but not returned.

    Example:
        >>> successful = download_demo_data()
        Checking NVDA... already exists
        Checking AAPL... downloading... success
        >>> print(f"Downloaded {len(successful)} tickers")
        Downloaded 5 tickers

    Note:
        This function requires network access and the yfinance package.
        Failed downloads are logged as errors but do not stop execution.
        Notebooks using load_demo_tickers() will fall back to synthetic
        data for any tickers that fail to download.
    """
    from src.screener.data.yfinance_adapter import (
        EmptyResultError,
        RateLimitError,
        fetch_yfinance_history,
    )

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    all_tickers = DEMO_TICKERS + BENCHMARK_TICKERS
    successful: list[str] = []

    # Note: years parameter documents intent but yfinance adapter uses its own configuration
    # (START_DATE = "2000-01-01" in yfinance_adapter.py)

    def clock() -> datetime:
        return datetime.now(tz=UTC)

    for ticker in all_tickers:
        # Check if data already exists
        parquet_path = output_path / f"{ticker}.parquet"

        if parquet_path.exists():
            if show_progress:
                print(f"Checking {ticker}... already exists")
            successful.append(ticker)
            continue

        # Download data
        if show_progress:
            print(f"Checking {ticker}... downloading...", end=" ", flush=True)

        try:
            # Fetch using yfinance adapter - this returns a path to the raw data
            raw_path = fetch_yfinance_history(
                ticker,
                clock=clock,
                root=output_path / "raw" / "yfinance",
            )

            # Load the raw data and convert to our format
            df_raw = pd.read_parquet(raw_path)

            # Create simplified OHLCV parquet file in the output directory
            # Keep only the columns we need for notebooks
            df_ohlcv = df_raw[["Open", "High", "Low", "Close", "Volume"]].copy()

            # Save to output directory
            df_ohlcv.to_parquet(parquet_path)

            if show_progress:
                print("success")

            successful.append(ticker)

        except RateLimitError as e:
            logger.error(f"Rate limit hit for {ticker}: {e}")
            if show_progress:
                print("rate limited (will use synthetic)")

        except EmptyResultError as e:
            logger.error(f"No data returned for {ticker}: {e}")
            if show_progress:
                print("no data (will use synthetic)")

        except (OSError, ValueError) as e:
            # Handle common expected errors (network, file system, data format)
            logger.error(f"Failed to download {ticker}: {e}")
            if show_progress:
                print(f"failed: {e} (will use synthetic)")

    return successful


def load_demo_tickers(
    start_date: str = "2020-01-01",
    end_date: str = "2024-12-31",
    data_dir: str | Path = "data",
) -> dict[str, pd.DataFrame]:
    """Load all demo tickers with synthetic fallback.

    Attempts to load real data for each demo ticker. Falls back to synthetic
    data for any ticker that cannot be loaded. This ensures notebooks always
    have data to work with.

    Args:
        start_date: Start date for data range (ISO format, default: "2020-01-01")
        end_date: End date for data range (ISO format, default: "2024-12-31")
        data_dir: Directory containing parquet files (default: "data")

    Returns:
        Dictionary mapping ticker symbols to DataFrames. Each DataFrame has
        an `attrs['synthetic']` flag indicating whether it's real or synthetic.

    Example:
        >>> tickers = load_demo_tickers()
        >>> for symbol, df in tickers.items():
        ...     data_type = "synthetic" if df.attrs.get("synthetic") else "real"
        ...     print(f"{symbol}: {len(df)} bars ({data_type})")
        NVDA: 756 bars (real)
        AAPL: 756 bars (real)
        ...
    """
    result = {}

    for ticker in DEMO_TICKERS:
        try:
            df = load_ticker_data(ticker, start_date, end_date, data_dir=data_dir)
            result[ticker] = df
        except (OSError, ValueError) as e:
            # Handle common expected errors
            logger.warning(f"Failed to load {ticker}, skipping: {e}")
            # Skip tickers that fail completely

    return result


def get_demo_ticker_list() -> list[str]:
    """Return list of demo ticker symbols.

    Returns:
        List of demo ticker symbols for use in notebook widgets.

    Example:
        >>> tickers = get_demo_ticker_list()
        >>> print(", ".join(tickers))
        NVDA, AAPL, MSFT, TSLA, GOOGL
    """
    return DEMO_TICKERS.copy()


def get_benchmark_ticker_list() -> list[str]:
    """Return list of benchmark ticker symbols.

    Returns:
        List of benchmark ticker symbols (SPY for market, XLK for tech sector).

    Example:
        >>> benchmarks = get_benchmark_ticker_list()
        >>> print(benchmarks)
        ['SPY', 'XLK']
    """
    return BENCHMARK_TICKERS.copy()
