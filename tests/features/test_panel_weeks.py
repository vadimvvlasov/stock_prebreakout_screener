"""Tests for the shared decision-week rule and weekly cut (#168, #181).

Synthetic data (synthetic=True): a hand-built ``WeeklyPanel`` with three
weeks ending Fri 2024-03-08, 03-15 and 03-22.
"""

from datetime import date

import numpy as np
import pytest

from screener.calendars.protocol import IsoWeek
from screener.data.weekly_resampler import WeeklyPanel
from screener.domain.enums import AdjustmentMode
from screener.features.panel_weeks import weekly_field, weeks_until

SYNTHETIC = True
ENDS = (date(2024, 3, 8), date(2024, 3, 15), date(2024, 3, 22))


def panel():
    values = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    return WeeklyPanel(
        tickers=("AAA", "BBB"),
        weeks=(IsoWeek(2024, 10), IsoWeek(2024, 11), IsoWeek(2024, 12)),
        week_end=ENDS,
        open=values, high=values, low=values, close=values, volume=values,
        complete=np.array([[True, False, True], [True, True, True]]),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("on", "expected"),
    [
        (date(2024, 3, 7), 0),  # before the first week_end
        (date(2024, 3, 8), 1),  # exactly on it
        (date(2024, 3, 21), 2),  # inside week 2
        (date(2024, 3, 25), 3),  # after the last
    ],
)
def test_weeks_until_counts_week_ends_on_or_before(on, expected):
    assert weeks_until(panel(), on) == expected


def test_weekly_field_cuts_first_n_weeks_and_blanks_incomplete():
    out = weekly_field(panel(), panel().close, 2)
    # AAA week 1 is incomplete -> NaN; BBB complete.
    np.testing.assert_array_equal(out, [[1.0, np.nan], [4.0, 5.0]])


def test_weekly_field_zero_weeks_gives_empty_rows():
    assert weekly_field(panel(), panel().close, 0).shape == (2, 0)
