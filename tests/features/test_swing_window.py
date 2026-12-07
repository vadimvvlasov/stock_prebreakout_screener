"""Tests for selecting the swing points of one ticker inside a base window.

Synthetic data (synthetic=True): swing points and prices are hand-made.
"""

import numpy as np

from screener.features.rising_lows import check_rising_lows
from screener.features.swing_points import (
    KIND_HIGH,
    KIND_LOW,
    SwingPoints,
    detect_swing_points,
)
from screener.features.swing_window import swings_in_window

SYNTHETIC = True
H, L = KIND_HIGH, KIND_LOW


def points(rows, n_weeks=20):
    """rows = [(ticker_row, extreme_idx, kind, price)]; confirmed at extreme + 2."""
    ticker, extreme, kind, price = (list(c) for c in zip(*rows, strict=True))
    extreme_arr = np.array(extreme, dtype=np.int64)
    return SwingPoints(
        ticker=np.array(ticker, dtype=np.int64),
        extreme_idx=extreme_arr,
        confirm_idx=extreme_arr + 2,
        kind=np.array(kind, dtype=np.int8),
        price=np.array(price, dtype=float),
        n_weeks=n_weeks,
    )


# Ticker 0 and ticker 1, decision week t = 12, window start 4.
MIXED = points(
    [
        (0, 2, H, 99.0),  # extreme before start -> out
        (0, 3, L, 80.0),  # extreme before start -> out
        (0, 5, H, 100.0),  # in
        (0, 6, L, 90.0),  # in
        (0, 8, L, 91.0),  # in
        (0, 9, H, 101.0),  # in
        (0, 10, L, 92.0),  # in, confirmed at 12 == t
        (0, 11, H, 102.0),  # confirmed at 13 > t -> out
        (1, 5, H, 50.0),  # other ticker -> out
        (1, 6, L, 40.0),  # other ticker -> out
    ]
)


def test_returns_highs_and_lows_inside_window_known_at_decision_week():
    out = swings_in_window(MIXED, 0, 4, 12)
    np.testing.assert_array_equal(out.high_prices, [100.0, 101.0])
    np.testing.assert_array_equal(out.high_idx, [5, 9])
    np.testing.assert_array_equal(out.low_prices, [90.0, 91.0, 92.0])
    np.testing.assert_array_equal(out.low_idx, [6, 8, 10])


def test_point_confirmed_after_decision_week_is_excluded():
    # High at 11 is confirmed at 13; at t = 13 it is included, at t = 12 not.
    assert 11 not in swings_in_window(MIXED, 0, 4, 12).high_idx
    np.testing.assert_array_equal(
        swings_in_window(MIXED, 0, 4, 13).high_idx, [5, 9, 11]
    )


def test_point_with_extreme_before_start_is_excluded_and_start_is_inclusive():
    out = swings_in_window(MIXED, 0, 3, 12)
    # start 3 includes the low at 3 (inclusive) but not the high at 2.
    np.testing.assert_array_equal(out.low_idx, [3, 6, 8, 10])
    np.testing.assert_array_equal(out.high_idx, [5, 9])


def test_points_of_other_tickers_are_never_returned():
    out = swings_in_window(MIXED, 1, 4, 12)
    np.testing.assert_array_equal(out.high_prices, [50.0])
    np.testing.assert_array_equal(out.low_prices, [40.0])


def test_highs_and_lows_are_never_mixed():
    # Same extreme week for a high and a low: each goes to its own list.
    sp = points([(0, 6, H, 110.0), (0, 6, L, 90.0)])
    out = swings_in_window(sp, 0, 0, 10)
    np.testing.assert_array_equal(out.high_prices, [110.0])
    np.testing.assert_array_equal(out.low_prices, [90.0])


def test_unsorted_input_comes_back_in_chronological_order():
    sp = points([(0, 9, L, 95.0), (0, 4, L, 90.0), (0, 7, L, 93.0)])
    out = swings_in_window(sp, 0, 0, 12)
    np.testing.assert_array_equal(out.low_idx, [4, 7, 9])
    np.testing.assert_array_equal(out.low_prices, [90.0, 93.0, 95.0])


def test_no_points_in_window_gives_empty_arrays_and_failing_rising_lows():
    out = swings_in_window(MIXED, 0, 11, 12)
    for arr in (out.high_prices, out.high_idx, out.low_prices, out.low_idx):
        assert arr.shape == (0,)
    lows = check_rising_lows(out.low_prices, out.low_idx, 1.0)
    assert lows.passed is False
    assert lows.n_lows == 0
    assert lows.enough_lows is False


def test_empty_swing_points_give_empty_arrays():
    sp = detect_swing_points(np.ones((1, 3)), np.ones((1, 3)))
    out = swings_in_window(sp, 0, 0, 2)
    assert out.high_prices.shape == out.low_idx.shape == (0,)


def test_works_on_detected_swing_points():
    # Highs: week 2 (12) is a five-bar swing high, confirmed at 4.
    high = np.array([[10.0, 11.0, 12.0, 11.0, 10.0, 10.5]])
    low = high - 1.0
    sp = detect_swing_points(high, low)
    np.testing.assert_array_equal(swings_in_window(sp, 0, 0, 4).high_prices, [12.0])
    assert swings_in_window(sp, 0, 0, 3).high_prices.size == 0
