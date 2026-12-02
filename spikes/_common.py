"""Shared helpers for the yfinance feasibility spikes (task 7).

Not a spike itself. Holds the sample definition, output paths and a hand-built
NYSE session calendar (no calendar dependency is allowed in this spike).
yfinance's own cache is redirected to data/spikes/ so nothing lands elsewhere.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import yfinance as yf
from dateutil.easter import easter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "spikes"
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "yf_cache").mkdir(exist_ok=True)
yf.set_tz_cache_location(str(OUT / "yf_cache"))

HISTORY_START = "2000-01-01"

# category -> list of candidate tickers (every candidate is fetched and reported).
# known_splits: {ISO date: ratio as yfinance reports it (new shares per old share)}
SAMPLE: list[dict] = [
    {"category": "large NYSE name", "ticker": "JPM"},
    {"category": "large NASDAQ name", "ticker": "MSFT"},
    {"category": "small cap", "ticker": "GPRO"},
    {"category": "SPY", "ticker": "SPY"},
    {"category": "sector ETF", "ticker": "XLK"},
    {"category": "delisted/bankrupt", "ticker": "SIVB"},
    {"category": "delisted/bankrupt", "ticker": "SIVBQ"},
    {"category": "delisted/bankrupt", "ticker": "BBBY"},
    {"category": "delisted/bankrupt", "ticker": "BBBYQ"},
    {"category": "delisted/bankrupt", "ticker": "FRC"},
    {"category": "delisted/bankrupt", "ticker": "SBNY"},
    {"category": "delisted/bankrupt", "ticker": "LEHMQ"},
    {"category": "delisted/bankrupt", "ticker": "TWTR"},
    {"category": "renamed ticker (old symbol)", "ticker": "FB"},
    {"category": "renamed ticker (new symbol)", "ticker": "META"},
    {"category": "renamed ticker (old symbol)", "ticker": "SQ"},
    {"category": "renamed ticker (new symbol)", "ticker": "XYZ"},
    {
        "category": "forward split",
        "ticker": "NVDA",
        "known_splits": {"2024-06-10": 10.0},
    },
    {
        "category": "reverse split",
        "ticker": "GE",
        "known_splits": {"2021-08-02": 0.125},
    },
    {"category": "dividend payer", "ticker": "KO"},
    {"category": "short history (IPO < 2y)", "ticker": "CRWV"},
    {"category": "short history (IPO < 2y)", "ticker": "CRCL"},
]

# Expected raw (unadjusted) close the day before a known split, from public
# records, to tell whether yfinance Close is split-adjusted.
KNOWN_RAW_PRE_SPLIT_CLOSE = {"NVDA": ("2024-06-07", 1208.88)}

_SPECIAL_CLOSURES = [
    "2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14",
    "2004-06-11", "2007-01-02", "2012-10-29", "2012-10-30",
    "2018-12-05", "2025-01-09",
]  # fmt: skip


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    d = dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: dt.date, saturday_to_friday: bool = True) -> dt.date | None:
    if d.weekday() == 5:
        return d - dt.timedelta(days=1) if saturday_to_friday else None
    if d.weekday() == 6:
        return d + dt.timedelta(days=1)
    return d


def nyse_holidays(year: int) -> set[dt.date]:
    """Regular NYSE full-day closures (valid for 1998 onward) plus special closures."""
    days: list[dt.date | None] = [
        _observed(dt.date(year, 1, 1), saturday_to_friday=False),  # New Year
        _nth_weekday(year, 1, 0, 3),  # MLK
        _nth_weekday(year, 2, 0, 3),  # Washington's birthday
        easter(year) - dt.timedelta(days=2),  # Good Friday
        _last_weekday(year, 5, 0),  # Memorial Day
        _observed(dt.date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),  # Labor Day
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
        _observed(dt.date(year, 12, 25)),
    ]
    if year >= 2022:
        days.append(_observed(dt.date(year, 6, 19)))  # Juneteenth
    out = {d for d in days if d is not None and d.year == year}
    out |= {
        dt.date.fromisoformat(s) for s in _SPECIAL_CLOSURES if s.startswith(str(year))
    }
    return out


def nyse_sessions(start: dt.date, end: dt.date) -> pd.DatetimeIndex:
    """Expected NYSE sessions in [start, end] (weekdays minus holidays)."""
    holidays: set[dt.date] = set()
    for y in range(start.year, end.year + 1):
        holidays |= nyse_holidays(y)
    days = pd.bdate_range(start, end)
    return pd.DatetimeIndex([d for d in days if d.date() not in holidays])


def csv_path(ticker: str, tag: str) -> Path:
    return OUT / f"{ticker}.{tag}.csv"


def meta_path(ticker: str, tag: str) -> Path:
    return OUT / f"{ticker}.{tag}.meta.json"
