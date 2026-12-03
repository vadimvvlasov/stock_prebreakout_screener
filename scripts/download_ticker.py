#!/usr/bin/env python3
"""Utility to download any ticker data for use in notebooks.

Usage:
    python scripts/download_ticker.py BTC-USD
    python scripts/download_ticker.py NVDA TSLA AAPL
"""

import sys
from pathlib import Path
from datetime import UTC, datetime
import pandas as pd

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.screener.data.yfinance_adapter import (
    fetch_yfinance_history,
    EmptyResultError,
    RateLimitError,
)


def download_ticker(ticker: str, output_dir: Path = Path("data")) -> bool:
    """Download a single ticker.
    
    Returns:
        True if successful, False otherwise.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = output_dir / f"{ticker}.parquet"
    
    # Check if already exists
    if parquet_path.exists():
        print(f"✓ {ticker}: already exists at {parquet_path}")
        return True
    
    print(f"Downloading {ticker}...", end=" ", flush=True)
    
    try:
        # Fetch using yfinance adapter
        raw_path = fetch_yfinance_history(
            ticker,
            clock=lambda: datetime.now(tz=UTC),
            root=output_dir / "raw" / "yfinance",
        )
        
        # Load and convert to OHLCV format
        df_raw = pd.read_parquet(raw_path)
        df_ohlcv = df_raw[["Open", "High", "Low", "Close", "Volume"]].copy()
        df_ohlcv.to_parquet(parquet_path)
        
        print(f"✓ success ({len(df_ohlcv)} rows, {df_ohlcv.index[0].date()} to {df_ohlcv.index[-1].date()})")
        return True
        
    except RateLimitError as e:
        print(f"✗ rate limited: {e}")
        return False
        
    except EmptyResultError as e:
        print(f"✗ no data: {e}")
        return False
        
    except Exception as e:
        print(f"✗ error: {e}")
        return False


def main():
    """Main entry point."""
    if len(sys.argv) < 2:
        print("Usage: python scripts/download_ticker.py TICKER [TICKER ...]")
        print("\nExamples:")
        print("  python scripts/download_ticker.py BTC-USD")
        print("  python scripts/download_ticker.py NVDA TSLA AAPL")
        sys.exit(1)
    
    tickers = sys.argv[1:]
    output_dir = Path("data")
    
    print(f"Downloading {len(tickers)} ticker(s) to {output_dir}/")
    print("=" * 70)
    
    successful = []
    failed = []
    
    for ticker in tickers:
        if download_ticker(ticker, output_dir):
            successful.append(ticker)
        else:
            failed.append(ticker)
    
    print("=" * 70)
    print(f"\nResults: {len(successful)} successful, {len(failed)} failed")
    
    if successful:
        print(f"\n✅ Successfully downloaded: {', '.join(successful)}")
        print("\nYou can now use these tickers in notebooks:")
        print("  uv run marimo edit notebooks/07_full_screener_demo.py")
    
    if failed:
        print(f"\n✗ Failed to download: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
