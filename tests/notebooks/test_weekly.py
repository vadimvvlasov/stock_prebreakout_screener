"""Tests for the notebook weekly-bar helper."""

from __future__ import annotations

import pandas as pd
from _support.weekly import COLUMNS, to_weekly


def _daily(days: list[str], close: float = 10.0) -> pd.DataFrame:
    index = pd.DatetimeIndex(pd.to_datetime(days))
    n = len(index)
    return pd.DataFrame(
        {
            "Open": [close + i for i in range(n)],
            "High": [close + i + 2 for i in range(n)],
            "Low": [close + i - 1 for i in range(n)],
            "Close": [close + i + 1 for i in range(n)],
            "Volume": [100.0] * n,
        },
        index=index,
    )


WEEK_1 = ["2024-01-08", "2024-01-09", "2024-01-10", "2024-01-11", "2024-01-12"]
WEEK_2 = ["2024-01-15", "2024-01-16", "2024-01-17"]


def test_complete_week_is_aggregated():
    weekly = to_weekly(_daily(WEEK_1))
    assert list(weekly.columns) == list(COLUMNS)
    assert len(weekly) == 1
    row = weekly.iloc[0]
    assert weekly.index[0] == pd.Timestamp("2024-01-12")
    assert row["Open"] == 10.0
    assert row["High"] == 16.0
    assert row["Low"] == 9.0
    assert row["Close"] == 15.0
    assert row["Volume"] == 500.0


def test_trailing_partial_week_is_dropped():
    weekly = to_weekly(_daily(WEEK_1 + WEEK_2))
    assert list(weekly.index) == [pd.Timestamp("2024-01-12")]


def test_week_with_missing_session_is_dropped():
    days = [d for d in WEEK_1 if d != "2024-01-10"]
    assert to_weekly(_daily(days)).empty


def test_holiday_week_ends_on_last_session():
    # 2024-01-15 is a market holiday; a synthetic bar on that day is ignored.
    week = ["2024-01-15", "2024-01-16", "2024-01-17", "2024-01-18", "2024-01-19"]
    weekly = to_weekly(_daily(week + ["2024-01-22"]))
    assert list(weekly.index) == [pd.Timestamp("2024-01-19")]
    assert weekly.iloc[0]["Open"] == 11.0  # first real session is the 16th


def test_empty_input_returns_empty_frame_with_columns():
    weekly = to_weekly(_daily([]))
    assert weekly.empty
    assert list(weekly.columns) == list(COLUMNS)


def test_attrs_and_timezone_are_preserved():
    daily = _daily(WEEK_1)
    daily.index = daily.index.tz_localize("America/New_York")
    daily.attrs["synthetic"] = True
    weekly = to_weekly(daily)
    assert weekly.attrs["synthetic"] is True
    assert str(weekly.index.tz) == "America/New_York"
