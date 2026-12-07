"""Tests for the shared price-chart helpers of the notebooks."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest
from _support.price_chart import VISIBLE_WEEKS, first_visible, log_price_axis


@pytest.mark.parametrize(
    ("n", "keep_from", "expected"),
    [
        # 200 weeks, nothing to keep: last two years, 200 - 104 = 96
        (200, None, 96),
        # base starts at week 50: keep 8 weeks of context, 50 - 8 = 42
        (200, 50, 42),
        # base starts inside the two-year view: two years win
        (200, 150, 96),
        # shorter than two years: start at the first week
        (50, None, 0),
        # keep_from near the start never goes below week 0
        (200, 3, 0),
    ],
)
def test_first_visible_keeps_two_years_or_the_marked_week(n, keep_from, expected):
    assert VISIBLE_WEEKS == 104
    assert first_visible(n, keep_from) == expected


def test_log_price_axis_pads_range_by_five_percent():
    fig, ax = plt.subplots()
    log_price_axis(ax, 100.0, 200.0)
    # 100 * 0.95 = 95, 200 * 1.05 = 210
    assert ax.get_ylim() == pytest.approx((95.0, 210.0))
    assert ax.get_yscale() == "log"
    plt.close(fig)


@pytest.mark.parametrize(
    ("low", "high", "first_label"),
    [
        # prices under 10 keep cents, so 2.00 and 2.30 do not both read "2"
        (2.0, 8.0, "2.00"),
        (100.0, 2000.0, "100"),
    ],
)
def test_log_price_axis_labels_plain_prices(low, high, first_label):
    fig, ax = plt.subplots()
    log_price_axis(ax, low, high, ticks=3)
    formatter = ax.yaxis.get_major_formatter()
    assert formatter(low, 0) == first_label
    plt.close(fig)
