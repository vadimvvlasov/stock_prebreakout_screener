"""Tests for the Wilder ATR calculator."""

import numpy as np
import pytest

from screener.features.atr import atr

TOL = 1e-12


def _flat(n, half_ranges, close=100.0):
    """Close fixed at ``close``; bar t has High = close + h, Low = close - l.

    With a constant close, TR[t] = h + l (the gap terms are h and l, both
    smaller or equal), so TR is chosen directly through ``half_ranges``.
    """
    c = np.full((1, n), close)
    ranges = np.array(half_ranges, dtype=float)
    return (c + ranges / 2)[:], (c - ranges / 2)[:], c


def _series(n, tr_value=2.0):
    return _flat(n, [tr_value] * n)


def test_atr_hand_computed_example_matches_seed_and_recursion():
    # 20 bars, close fixed at 100. TR[1..7] = 2, TR[8..14] = 4, TR[15] = 6,
    # TR[16] = 1 (range index 0 is irrelevant, TR[0] is NaN).
    # Seed ATR[14] = (7*2 + 7*4) / 14 = 3.
    # ATR[15] = (3*13 + 6) / 14 = 45/14.
    # ATR[16] = (45/14*13 + 1) / 14 = 599/196.
    ranges = [2] * 8 + [4] * 7 + [6, 1, 2, 2, 2]
    high, low, close = _flat(20, ranges)
    a, pct = atr(high, low, close)
    assert a[0, 14] == pytest.approx(3.0, abs=TOL)
    assert a[0, 15] == pytest.approx(45 / 14, abs=TOL)
    assert a[0, 16] == pytest.approx(599 / 196, abs=TOL)
    assert pct[0, 14] == pytest.approx(0.03, abs=TOL)
    assert pct[0, 16] == pytest.approx(599 / 196 / 100, abs=TOL)


def test_atr_true_range_uses_previous_close_gaps():
    # period 1: ATR == TR. Bar 1 gaps up: High 112, Low 110, prev close 100
    # -> max(2, 12, 10) = 12. Bar 2 gaps down: High 95, Low 90, prev close
    # 111 -> max(5, 16, 21) = 21.
    high = np.array([[101.0, 112.0, 95.0]])
    low = np.array([[99.0, 110.0, 90.0]])
    close = np.array([[100.0, 111.0, 92.0]])
    a, _ = atr(high, low, close, period=1)
    assert np.isnan(a[0, 0])
    assert a[0, 1] == pytest.approx(12.0, abs=TOL)
    assert a[0, 2] == pytest.approx(21.0, abs=TOL)


@pytest.mark.parametrize(("n_bars", "n_valid"), [(14, 0), (15, 1), (16, 2)])
def test_atr_boundary_lengths_first_value_at_index_14(n_bars, n_valid):
    a, _ = atr(*_series(n_bars))
    assert a.shape == (1, n_bars)
    assert np.isnan(a[0, :14]).all()
    assert (~np.isnan(a[0])).sum() == n_valid


@pytest.mark.parametrize("n_bars", [0, 1, 5, 14])
def test_atr_short_or_empty_series_returns_all_nan_without_raising(n_bars):
    a, pct = atr(*_series(n_bars))
    assert a.shape == pct.shape == (1, n_bars)
    assert np.isnan(a).all()
    assert np.isnan(pct).all()


def test_atr_zero_tickers_returns_empty_output():
    empty = np.empty((0, 20))
    a, pct = atr(empty, empty, empty)
    assert a.shape == pct.shape == (0, 20)


def test_atr_nan_in_high_resets_until_new_seed():
    high, low, close = _series(40)
    high[0, 20] = np.nan
    a, _ = atr(high, low, close)
    # TR[20] NaN; TR[21..34] are 14 valid TRs -> new seed at index 34.
    assert not np.isnan(a[0, :20][14:]).any()
    assert np.isnan(a[0, 20:34]).all()
    assert a[0, 34] == pytest.approx(2.0, abs=TOL)
    assert a[0, 39] == pytest.approx(2.0, abs=TOL)


def test_atr_nan_close_invalidates_two_trs():
    high, low, close = _series(40)
    close[0, 20] = np.nan
    a, pct = atr(high, low, close)
    # TR[20] and TR[21] NaN; TR[22..35] valid -> new seed at index 35.
    assert np.isnan(a[0, 20:35]).all()
    assert a[0, 35] == pytest.approx(2.0, abs=TOL)
    assert np.isnan(pct[0, 20])


def test_atr_nan_is_not_forward_filled_or_interpolated():
    high, low, close = _series(40)
    low[0, 18] = np.nan
    a, _ = atr(high, low, close)
    assert np.isnan(a[0, 18:32]).all()


def test_atr_rows_are_independent():
    h, l, c = _series(30)
    base, base_pct = atr(h, l, c)
    nan_row = np.full((1, 30), np.nan)
    short = np.vstack([h, nan_row])
    a, pct = atr(short, np.vstack([l, nan_row]), np.vstack([c, nan_row]))
    np.testing.assert_array_equal(a[0], base[0])
    np.testing.assert_array_equal(pct[0], base_pct[0])
    assert np.isnan(a[1]).all()
    assert np.isnan(pct[1]).all()


def test_atr_pct_nan_where_close_nan_or_non_positive():
    high, low, close = _series(20)
    close[0, 16] = 0.0
    close[0, 17] = -1.0
    close[0, 18] = np.nan
    with np.errstate(all="raise"):
        _, pct = atr(high, low, close)
    assert not np.isinf(pct).any()
    assert np.isnan(pct[0, 16:19]).all()


def test_atr_has_no_look_ahead():
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(size=(3, 60)), axis=1)
    high = close + rng.uniform(0.1, 1.0, size=close.shape)
    low = close - rng.uniform(0.1, 1.0, size=close.shape)
    full, full_pct = atr(high, low, close)
    cut = 40
    part, part_pct = atr(high[:, :cut], low[:, :cut], close[:, :cut])
    np.testing.assert_array_equal(full[:, :cut], part)
    np.testing.assert_array_equal(full_pct[:, :cut], part_pct)
    altered = high.copy()
    altered[:, cut:] *= 3
    alt, _ = atr(altered, low, close)
    np.testing.assert_array_equal(full[:, :cut], alt[:, :cut])


def test_atr_daily_and_weekly_inputs_give_identical_output():
    rng = np.random.default_rng(1)
    close = 50 + np.cumsum(rng.normal(size=(2, 30)), axis=1)
    high = close + 1
    low = close - 1
    daily = atr(high, low, close)
    weekly = atr(high.copy(), low.copy(), close.copy())
    np.testing.assert_array_equal(daily[0], weekly[0])
    np.testing.assert_array_equal(daily[1], weekly[1])


def test_atr_does_not_mutate_inputs():
    high, low, close = _series(25)
    high[0, 3] = np.nan
    copies = [x.copy() for x in (high, low, close)]
    atr(high, low, close)
    for original, copy in zip((high, low, close), copies, strict=True):
        np.testing.assert_array_equal(original, copy)


def test_atr_is_deterministic():
    args = _series(30)
    first = atr(*args)
    second = atr(*args)
    np.testing.assert_array_equal(first[0], second[0])


def test_atr_mismatched_shapes_raise_value_error():
    with pytest.raises(ValueError):
        atr(np.ones((1, 20)), np.ones((1, 19)), np.ones((1, 20)))


def test_atr_non_2d_input_raises_value_error():
    with pytest.raises(ValueError):
        atr(np.ones(20), np.ones(20), np.ones(20))


@pytest.mark.parametrize("period", [0, -3])
def test_atr_period_below_one_raises_value_error(period):
    with pytest.raises(ValueError):
        atr(*_series(20), period=period)
