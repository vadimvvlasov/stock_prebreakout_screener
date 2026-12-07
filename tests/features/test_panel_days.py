"""Tests for the shared decision-day rule of the daily-panel wrappers.

Synthetic data (synthetic=True): three sessions Thu 2023-01-05, Fri 01-06,
Mon 01-09; values are irrelevant to the rule.
"""

from datetime import date

import numpy as np
import pytest

from screener.data.panel_loader import VALID, Panel
from screener.domain.enums import AdjustmentMode
from screener.features.panel_days import daily_field, days_until

SYNTHETIC = True
DAYS = (date(2023, 1, 5), date(2023, 1, 6), date(2023, 1, 9))


def panel():
    c = np.ones((1, len(DAYS)))
    return Panel(
        tickers=("AAA",),
        dates=DAYS,
        open=c, high=c, low=c, close=c, volume=c,
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("on", "expected"),
    [
        (date(2023, 1, 4), 0),  # before the first session
        (date(2023, 1, 5), 1),  # exactly on the first session
        (date(2023, 1, 7), 2),  # Saturday -> Friday
        (date(2023, 1, 8), 2),  # Sunday -> Friday
        (date(2023, 1, 9), 3),  # last session
        (date(2023, 1, 10), 3),  # after the last session
    ],
)
def test_days_until_counts_dates_on_or_before_decision_date(on, expected):
    assert days_until(panel(), on) == expected


def test_daily_field_rows_follow_given_tickers_and_are_a_copy():
    values = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    two = Panel(
        tickers=("AAA", "BBB"),
        dates=DAYS,
        open=values, high=values, low=values, close=values, volume=values,
        quality=np.full(values.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )  # fmt: skip
    out = daily_field(two, ("BBB", "AAA"), two.close)
    # Rows picked by ticker: BBB (4, 5, 6) first, then AAA (1, 2, 3).
    assert out.tolist() == [[4.0, 5.0, 6.0], [1.0, 2.0, 3.0]]
    out[0, 0] = 99.0
    assert two.close[1, 0] == 4.0


def test_daily_field_no_tickers_gives_zero_rows():
    assert daily_field(panel(), (), panel().close).shape == (0, len(DAYS))
