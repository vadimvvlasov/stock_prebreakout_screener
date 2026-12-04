"""Shared utilities for visualization notebooks.

This module provides helper functions used across multiple marimo notebooks
for data loading, validation, and visualization enhancements.
"""

from __future__ import annotations

import zlib
from datetime import date
from pathlib import Path

import pandas as pd

from _support.synthetic_ohlcv import SeriesSpec, Trend, generate

# Repo-level data cache, independent of the working directory
DATA_DIR = Path(__file__).resolve().parents[2] / "data"

# Demo tickers - well-known tech stocks for demonstration
DEMO_TICKERS = ["NVDA", "AAPL", "MSFT", "TSLA", "GOOGL"]
BENCHMARK_TICKERS = ["SPY", "XLK"]

# Default tickers for notebook widgets - these match the demo data infrastructure
DEFAULT_DEMO_TICKER = "NVDA"  # Default selection in ticker widgets (from DEMO_TICKERS)
DEFAULT_BENCHMARK = "SPY"  # Default benchmark selection (from BENCHMARK_TICKERS)


def load_ticker_data(
    ticker: str,
    start_date: str | date,
    end_date: str | date,
    data_dir: Path | str = DATA_DIR,
) -> pd.DataFrame:
    """Load OHLCV data with synthetic fallback.

    Attempts to load real data from `data_dir/<ticker>.parquet`. If the file
    does not exist, generates deterministic synthetic data using a ticker-based
    seed for reproducibility.

    Args:
        ticker: Stock ticker symbol (e.g., "AAPL", "TSLA")
        start_date: Start date for data range (ISO format or date object)
        end_date: End date for data range (ISO format or date object)
        data_dir: Directory containing parquet files (default: the repo data/ directory)

    Returns:
        DataFrame with OHLCV columns (Open, High, Low, Close, Volume) and
        DatetimeIndex. The DataFrame has an `attrs['synthetic']` flag:
        - False if loaded from real data
        - True if generated synthetically

    Example:
        >>> df = load_ticker_data("AAPL", "2020-01-01", "2024-12-31")
        >>> if df.attrs.get("synthetic", False):
        ...     print("Using synthetic data")
    """
    # Try loading real data
    data_path = Path(data_dir)
    snapshot_path = data_path / f"{ticker}.parquet"

    if snapshot_path.exists():
        try:
            df = pd.read_parquet(snapshot_path)
            
            # Convert string dates to pd.Timestamp for comparison
            if isinstance(start_date, str):
                start_ts = pd.to_datetime(start_date)
            else:
                start_ts = pd.to_datetime(start_date)
            
            if isinstance(end_date, str):
                end_ts = pd.to_datetime(end_date)
            else:
                end_ts = pd.to_datetime(end_date)
            
            # Localize timestamps to match DataFrame index timezone if needed
            if df.index.tz is not None:
                if start_ts.tz is None:
                    start_ts = start_ts.tz_localize(df.index.tz)
                if end_ts.tz is None:
                    end_ts = end_ts.tz_localize(df.index.tz)
            
            # Filter by date range
            df = df[(df.index >= start_ts) & (df.index <= end_ts)]
            
            df.attrs["synthetic"] = False
            return df
        except (FileNotFoundError, OSError, ValueError):
            # Fall through to synthetic generation on any error
            pass

    # Fallback to synthetic data with deterministic seed
    # crc32, not hash(): str hashes are randomised per process
    seed = zlib.crc32(ticker.encode())

    # Convert string dates to date objects if needed
    if isinstance(start_date, str):
        start_date = date.fromisoformat(start_date)
    if isinstance(end_date, str):
        end_date = date.fromisoformat(end_date)

    # Calculate number of trading days (approximate: 252 trading days/year)
    days_between = (end_date - start_date).days
    num_sessions = int(days_between * 252 / 365)

    # Generate a simple trend series for visualization purposes
    spec = SeriesSpec(
        start=start_date,
        seed=seed,
        segments=(Trend(length=num_sessions, total_return=0.5, volatility=0.02),),
    )

    series = generate(spec)

    # Convert to DataFrame
    data = {
        "Open": [b.open for b in series.bars],
        "High": [b.high for b in series.bars],
        "Low": [b.low for b in series.bars],
        "Close": [b.close for b in series.bars],
        "Volume": [b.volume for b in series.bars],
    }

    df = pd.DataFrame(
        data,
        index=pd.DatetimeIndex([b.date for b in series.bars]),
    )

    # Mark as synthetic
    df.attrs["synthetic"] = True
    df.attrs["ticker"] = ticker

    return df


def validate_ticker(ticker: str) -> str | None:
    """Validate ticker symbol input.

    Checks for common ticker validation rules:
    - Not empty or whitespace-only
    - Contains only alphanumeric characters, dots, and hyphens

    Args:
        ticker: Ticker symbol to validate

    Returns:
        None if valid, error message string if invalid

    Example:
        >>> validate_ticker("AAPL")
        None
        >>> validate_ticker("")
        'Ticker cannot be empty'
        >>> validate_ticker("INVALID@TICKER")
        'Ticker contains invalid characters'
    """
    if not ticker or not ticker.strip():
        return "Ticker cannot be empty"

    # Allow alphanumeric, dots (for BRK.B), and hyphens
    cleaned = ticker.replace(".", "").replace("-", "")
    if not cleaned.isalnum():
        return "Ticker contains invalid characters"

    return None


def add_synthetic_watermark(fig) -> None:
    """Add 'SYNTHETIC DATA' watermark to matplotlib figure.

    Adds a semi-transparent watermark text to indicate the data is not real
    market data. The watermark is centered near the top of the figure.

    Args:
        fig: Matplotlib figure object to annotate

    Example:
        >>> fig, ax = plt.subplots()
        >>> # ... plotting code ...
        >>> if df.attrs.get("synthetic", False):
        ...     add_synthetic_watermark(fig)
    """
    fig.text(
        0.5,  # x: centered
        0.95,  # y: near top
        "SYNTHETIC DATA",
        ha="center",
        va="top",
        fontsize=14,
        alpha=0.3,
        color="red",
        weight="bold",
    )


def get_demo_ticker_suggestions() -> str:
    """Get comma-separated string of demo tickers for notebook widgets.

    Returns:
        String with demo tickers in format suitable for text input widget
        (e.g., "NVDA, AAPL, MSFT, TSLA, GOOGL")

    Example:
        >>> suggestions = get_demo_ticker_suggestions()
        >>> ticker_input = mo.ui.text(
        ...     value=DEFAULT_DEMO_TICKER,
        ...     placeholder=suggestions,
        ...     label="Ticker"
        ... )
    """
    return ", ".join(DEMO_TICKERS)
