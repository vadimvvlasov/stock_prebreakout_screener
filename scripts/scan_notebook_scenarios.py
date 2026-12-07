#!/usr/bin/env python3
"""Find past days on which a demo ticker was a screener candidate.

Replays the notebook pipeline every 4 weeks from 2012 on the cached real data
in ``data/`` and writes the candidate days to
``notebooks/_support/historical_scenarios.csv``, which notebooks 07 and 08
offer as scenarios. Takes several minutes.

Usage:
    uv run python scripts/scan_notebook_scenarios.py
    uv run python scripts/scan_notebook_scenarios.py NVDA AAPL
"""

import datetime as dt
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "notebooks"))  # the notebooks' _support package

from _support.helpers import load_ticker_data
from _support.scenarios import scan, write_scenarios

DEFAULT_TICKERS = ("NVDA", "AAPL", "MSFT", "TSLA", "GOOGL")
FIRST_DAY = "2012-01-06"
STEP = "28D"


def main(tickers: list[str]) -> int:
    start, end = dt.date(2000, 1, 1), dt.date.today()
    benchmarks = {
        "spy": load_ticker_data("SPY", start, end),
        "sector": load_ticker_data("XLK", start, end),
        "industry": None,
    }
    if any(f.attrs.get("synthetic") for f in benchmarks.values() if f is not None):
        print("SPY or XLK is not in data/: run notebook 01 first", file=sys.stderr)
        return 1
    days = [d.date() for d in pd.date_range(FIRST_DAY, end, freq=STEP)]
    found = []
    for ticker in tickers:
        daily = load_ticker_data(ticker, start, end)
        if daily.attrs.get("synthetic"):
            print(f"{ticker}: no real data in data/, skipped", file=sys.stderr)
            continue
        hits = [s for s in scan(ticker, daily, benchmarks, days) if s.is_candidate]
        print(f"{ticker}: {len(hits)} candidate days of {len(days)}", flush=True)
        found += hits
    write_scenarios(sorted(found, key=lambda s: (s.as_of, s.ticker)))
    return 0


if __name__ == "__main__":
    sys.exit(main([t.upper() for t in sys.argv[1:]] or list(DEFAULT_TICKERS)))
