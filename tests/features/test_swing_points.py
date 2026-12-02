"""Tests for the weekly swing point detector."""

import numpy as np
import pytest

from screener.features.swing_points import (
    KIND_HIGH,
    KIND_LOW,
    detect_swing_points,
)

NAN = np.nan


def _row(values):
    return np.array([values], dtype=float)


def _detect_high(values):
    """Detect on a one-row High series with a flat, non-swinging Low."""
    h = _row(values)
    return detect_swing_points(h, np.zeros_like(h))


def _detect_low(values):
    l_ = _row(values)
    return detect_swing_points(np.full_like(l_, 100.0), l_)


def test_hand_computed_example_returns_expected_points():
    #           week: 0  1  2  3  4  5  6  7  8  9
    high = _row([1, 2, 5, 3, 2, 4, 9, 6, 5, 4])
    low = _row([5, 4, 3, 2, 0, 3, 4, 5, 6, 7])
    # High: week 2 (5) beats 1,2,3,2 -> swing high. Week 6 (9) beats
    # 2,4,6,5 -> swing high. Week 5 (4) is not above week 6.
    # Low: week 4 (0) is below 3,2,3,4 -> swing low. Week 3 (2) not below 0.
    sp = detect_swing_points(high, low)
    assert sp.ticker.tolist() == [0, 0, 0]
    assert sp.extreme_idx.tolist() == [2, 4, 6]
    assert sp.confirm_idx.tolist() == [4, 6, 8]
    assert sp.kind.tolist() == [KIND_HIGH, KIND_LOW, KIND_HIGH]
    assert sp.price.tolist() == [5.0, 0.0, 9.0]


def test_swing_high_strictly_greater_than_four_neighbours_is_detected():
    sp = _detect_high([1, 2, 3, 2, 1])
    assert sp.extreme_idx.tolist() == [2]
    assert sp.kind.tolist() == [KIND_HIGH]
    assert sp.price.tolist() == [3.0]


def test_swing_low_strictly_lower_than_four_neighbours_is_detected():
    sp = _detect_low([3, 2, 1, 2, 3])
    assert sp.extreme_idx.tolist() == [2]
    assert sp.kind.tolist() == [KIND_LOW]
    assert sp.price.tolist() == [1.0]


@pytest.mark.parametrize("tie_pos", [0, 1, 3, 4])
def test_swing_high_tie_with_a_neighbour_is_not_a_point(tie_pos):
    values = [1.0, 2.0, 3.0, 2.0, 1.0]
    values[tie_pos] = 3.0
    assert len(_detect_high(values)) == 0


@pytest.mark.parametrize("tie_pos", [0, 1, 3, 4])
def test_swing_low_tie_with_a_neighbour_is_not_a_point(tie_pos):
    values = [3.0, 2.0, 1.0, 2.0, 3.0]
    values[tie_pos] = 1.0
    assert len(_detect_low(values)) == 0


@pytest.mark.parametrize("nan_pos", [0, 1, 2, 3, 4])
def test_swing_high_nan_in_window_is_not_a_point(nan_pos):
    values = [1.0, 2.0, 3.0, 2.0, 1.0]
    values[nan_pos] = NAN
    assert len(_detect_high(values)) == 0


@pytest.mark.parametrize("nan_pos", [0, 1, 2, 3, 4])
def test_swing_low_nan_in_window_is_not_a_point(nan_pos):
    values = [3.0, 2.0, 1.0, 2.0, 3.0]
    values[nan_pos] = NAN
    assert len(_detect_low(values)) == 0


def test_nan_high_does_not_block_swing_low_at_same_week():
    high = _row([NAN, NAN, NAN, NAN, NAN])
    low = _row([3, 2, 1, 2, 3])
    sp = detect_swing_points(high, low)
    assert sp.extreme_idx.tolist() == [2]
    assert sp.kind.tolist() == [KIND_LOW]


def test_outside_week_returns_high_and_low_as_two_points_high_first():
    high = _row([1, 2, 9, 2, 1])
    low = _row([5, 4, 0, 4, 5])
    sp = detect_swing_points(high, low)
    assert sp.extreme_idx.tolist() == [2, 2]
    assert sp.kind.tolist() == [KIND_HIGH, KIND_LOW]
    assert sp.price.tolist() == [9.0, 0.0]


def test_edge_weeks_never_produce_points_even_when_global_extremes():
    # Highest high at 0,1,n-2,n-1 in turn; lows mirrored.
    n = 9
    for edge in (0, 1, n - 2, n - 1):
        high = np.ones((1, n))
        high[0, edge] = 100.0
        low = np.ones((1, n))
        low[0, edge] = -100.0
        assert len(detect_swing_points(high, low)) == 0


@pytest.mark.parametrize("n", [0, 1, 2, 3, 4])
def test_short_series_returns_empty_without_raising(n):
    sp = detect_swing_points(np.ones((2, n)), np.ones((2, n)))
    assert len(sp) == 0
    assert sp.n_weeks == n


def test_five_weeks_yields_at_most_the_point_at_index_two():
    high = _row([1, 2, 3, 2, 1])
    low = _row([3, 2, 1, 2, 3])
    sp = detect_swing_points(high, low)
    assert sp.extreme_idx.tolist() == [2, 2]


def test_zero_tickers_returns_empty():
    sp = detect_swing_points(np.empty((0, 10)), np.empty((0, 10)))
    assert len(sp) == 0


def test_rows_are_independent():
    a = [1, 2, 5, 2, 1, 2, 1]
    b = [1, 1, 1, 1, 1, 1, 1]
    c = [9, 8, 7, 8, 9, 8, 9]
    h1 = np.array([a, b])
    h2 = np.array([a, c])
    zeros = np.zeros_like(h1)
    p1 = detect_swing_points(h1, zeros).known_as_of(6)
    p2 = detect_swing_points(h2, zeros).known_as_of(6)
    row0_1 = p1.extreme_idx[p1.ticker == 0].tolist()
    row0_2 = p2.extreme_idx[p2.ticker == 0].tolist()
    assert row0_1 == row0_2 == [2]


def test_known_as_of_boundary_absent_at_i_plus_1_present_at_i_plus_2():
    sp = _detect_high([1, 2, 5, 2, 1, 1, 1])  # swing high at week 2
    assert len(sp.known_as_of(3)) == 0
    at_4 = sp.known_as_of(4)
    assert at_4.extreme_idx.tolist() == [2]
    assert at_4.confirm_idx.tolist() == [4]


def test_known_as_of_returns_only_confirmed_points():
    high = _row([1, 2, 5, 2, 1, 2, 9, 2, 1])  # highs at 2 and 6
    sp = detect_swing_points(high, np.zeros_like(high))
    assert sp.known_as_of(7).extreme_idx.tolist() == [2]
    assert sp.known_as_of(8).extreme_idx.tolist() == [2, 6]


@pytest.mark.parametrize("t", [-1, 9, 100])
def test_known_as_of_out_of_range_raises_value_error(t):
    sp = _detect_high([1, 2, 5, 2, 1, 2, 9, 2, 1])
    with pytest.raises(ValueError):
        sp.known_as_of(t)


def _same(a, b):
    return (
        a.ticker.tolist() == b.ticker.tolist()
        and a.extreme_idx.tolist() == b.extreme_idx.tolist()
        and a.confirm_idx.tolist() == b.confirm_idx.tolist()
        and a.kind.tolist() == b.kind.tolist()
        and a.price.tolist() == b.price.tolist()
    )


@pytest.mark.parametrize("t", range(12))
def test_known_as_of_matches_on_truncated_data(t):
    rng = np.random.default_rng(7)
    high = rng.integers(1, 20, size=(3, 12)).astype(float)
    low = high - rng.integers(1, 5, size=(3, 12))
    full = detect_swing_points(high, low).known_as_of(t)
    cut = detect_swing_points(high[:, : t + 1], low[:, : t + 1]).known_as_of(t)
    assert _same(full, cut)


@pytest.mark.parametrize("t", range(12))
def test_known_as_of_unchanged_when_later_weeks_are_changed(t):
    rng = np.random.default_rng(11)
    high = rng.integers(1, 20, size=(2, 12)).astype(float)
    low = high - rng.integers(1, 5, size=(2, 12))
    before = detect_swing_points(high, low).known_as_of(t)
    high2, low2 = high.copy(), low.copy()
    high2[:, t + 1 :] = 1000.0
    low2[:, t + 1 :] = -1000.0
    after = detect_swing_points(high2, low2).known_as_of(t)
    assert _same(before, after)


def test_result_order_is_ticker_then_index_then_high_before_low():
    high = np.array([[1, 2, 9, 2, 1, 2, 9, 2, 1]] * 2, dtype=float)
    low = np.array([[5, 4, 0, 4, 5, 4, 5, 4, 5]] * 2, dtype=float)
    sp = detect_swing_points(high, low)
    assert sp.ticker.tolist() == [0, 0, 0, 1, 1, 1]
    assert sp.extreme_idx.tolist() == [2, 2, 6, 2, 2, 6]
    assert sp.kind.tolist() == [KIND_HIGH, KIND_LOW, KIND_HIGH] * 2


def test_inputs_are_not_mutated():
    high = _row([1, 2, 5, 2, 1, 2, 1])
    low = _row([0, 0, 0, 0, 0, 0, 0])
    h0, l0 = high.copy(), low.copy()
    detect_swing_points(high, low)
    assert np.array_equal(high, h0) and np.array_equal(low, l0)


def test_mismatched_shapes_raise_value_error():
    with pytest.raises(ValueError):
        detect_swing_points(np.ones((1, 6)), np.ones((1, 7)))


def test_non_2d_input_raises_value_error():
    with pytest.raises(ValueError):
        detect_swing_points(np.ones(6), np.ones(6))
