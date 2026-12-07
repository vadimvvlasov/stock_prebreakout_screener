"""Tests for the shared decision-day rule of the daily-panel wrappers.

Synthetic data (synthetic=True): three sessions Thu 2023-01-05, Fri 01-06,
Mon 01-09; values are irrelevant to the rule.
"""

from datetime import date

import numpy as np
import pytest

from screener.data.panel_loader import Panel
from screener.domain.enums import AdjustmentMode
from screener.features.panel_days import days_until

SYNTHETIC = True
DAYS = (date(2023, 1, 5), date(2023, 1, 6), date(2023, 1, 9))


def panel():
    c = np.ones((1, len(DAYS)))
    return Panel(
        tickers=("AAA",),
        dates=DAYS,
        open=c, high=c, low=c, close=c, volume=c,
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
