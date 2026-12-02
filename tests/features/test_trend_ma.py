"""Tests for the 30-week moving average trend check."""

import numpy as np
import pytest

from screener.features.trend_ma import above, rising, sma, trend_ok


def _ramp(n, k=1):
    return np.arange(1.0, n + 1.0).reshape(1, n) * k


def test_trend_ok_small_window_hand_computed_example():
    # window=3, lookback=1, closes 1 2 3 4 3 2 5 6.
    # sma: w2=2, w3=3, w4=10/3, w5=3, w6=10/3, w7=13/3.
    # rising (sma[t] > sma[t-1]): w3 T, w4 T, w5 F, w6 T, w7 T.
    # above (close > sma): w2 1.. close 3>2 T, w3 4>3 T, w4 3>10/3 F,
    # w5 2>3 F, w6 5>10/3 T, w7 6>13/3 T.
    # trend_ok = above & rising: w0-w2 F (w2 has no previous sma), w3 T,
    # w4 F, w5 F, w6 T, w7 T.
    close = np.array([[1.0, 2, 3, 4, 3, 2, 5, 6]])
    got = trend_ok(close, window=3, rising_lookback=1)
    assert got.tolist() == [[False, False, False, True, False, False, True, True]]


def test_sma_default_window_on_linear_ramp_equals_hand_value():
    # closes 1..40: mean of t-29..t (1-based values t-28..t+1) is t - 13.5 + 1
    # = (t+1) - 14.5. At index 29: mean(1..30) = 15.5; index 39: mean(11..40) = 25.5.
    s = sma(_ramp(40))
    assert np.isnan(s[0, :29]).all()
    assert s[0, 29] == 15.5
    assert s[0, 39] == 25.5


def test_trend_ok_default_ramp_true_from_week_33():
    got = trend_ok(_ramp(40))
    assert not got[0, :33].any()
    assert got[0, 33:].all()


@pytest.mark.parametrize(("week", "expected"), [(32, False), (33, True)])
def test_trend_ok_boundary_at_first_rising_week(week, expected):
    assert bool(trend_ok(_ramp(40))[0, week]) is expected


@pytest.mark.parametrize("n", [0, 1, 29])
def test_trend_ok_short_series_all_false(n):
    got = trend_ok(np.ones((2, n)))
    assert got.shape == (2, n)
    assert got.dtype == np.bool_
    assert not got.any()


def test_trend_ok_empty_weeks_axis_returns_empty_without_raising():
    got = trend_ok(np.empty((3, 0)))
    assert got.shape == (3, 0)


def test_trend_ok_nan_in_middle_false_until_w_plus_33():
    n, w = 100, 50
    close = _ramp(n)
    close[0, w] = np.nan
    got = trend_ok(close)[0]
    # NaN at 50: sma NaN for 50..79; rising needs sma[t-4], so False to 83.
    assert not got[w : w + 34].any()
    assert got[w + 34 :].all()
    assert got[33:w].all()


def test_sma_nan_close_makes_exactly_window_values_nan():
    close = _ramp(60)
    close[0, 40] = np.nan
    s = sma(close)
    assert np.isnan(s[0, 40:60]).all()
    assert not np.isnan(s[0, 29:40]).any()


def test_trend_ok_close_equal_to_sma_is_not_above():
    # window=2: closes 10, 10, 10 -> sma 10, close == sma.
    assert not above(np.full((1, 3), 10.0), sma(np.full((1, 3), 10.0), 2)).any()


def test_trend_ok_flat_series_is_not_rising():
    flat = np.full((1, 50), 10.0)
    assert not rising(sma(flat)).any()
    assert not trend_ok(flat).any()


def test_trend_ok_last_week_nan_is_false_and_earlier_unchanged():
    close = _ramp(45)
    full = trend_ok(close)
    close[0, -1] = np.nan
    got = trend_ok(close)
    assert not got[0, -1]
    assert full[0, -1]
    assert (got[0, :-1] == full[0, :-1]).all()


def test_trend_ok_appending_or_changing_later_weeks_keeps_earlier_columns():
    rng = np.random.default_rng(0)
    close = 100 + np.cumsum(rng.normal(0.5, 1.0, size=(3, 80)), axis=1)
    full = trend_ok(close)
    for t in (35, 50, 79):
        assert (trend_ok(close[:, : t + 1])[:, t] == full[:, t]).all()
    changed = close.copy()
    changed[:, 60:] = rng.normal(100, 50, size=(3, 20))
    assert (trend_ok(changed)[:, :60] == full[:, :60]).all()


def test_trend_ok_rows_are_independent():
    a = np.vstack([_ramp(45)[0], np.full(45, 10.0)])
    b = a.copy()
    b[1] = _ramp(45)[0][::-1]
    assert (trend_ok(a)[0] == trend_ok(b)[0]).all()


def test_trend_ok_result_is_bool_with_input_shape_even_with_nan():
    close = _ramp(45)
    close[0, 5] = np.nan
    got = trend_ok(close)
    assert got.dtype == np.bool_
    assert got.shape == close.shape


def test_trend_ok_non_positive_closes_follow_ordering_rules_only():
    # Falling ramp through zero is simply not rising; no hidden filter.
    assert not trend_ok(-_ramp(45)).any()
    # Rising ramp that starts negative: ordering rules alone give True.
    assert trend_ok(_ramp(45) - 100.0)[0, 40]


def test_trend_ok_infinite_close_follows_ordering_rules():
    close = _ramp(45)
    close[0, 44] = np.inf
    # inf in the window makes sma inf at 44; inf > inf is False.
    assert not trend_ok(close)[0, 44]


@pytest.mark.parametrize(
    ("kwargs", "close"),
    [
        ({}, np.ones(5)),
        ({}, np.ones((1, 2, 3))),
        ({"window": 0}, np.ones((1, 5))),
        ({"rising_lookback": 0}, np.ones((1, 5))),
    ],
)
def test_trend_ok_invalid_arguments_raise_value_error(kwargs, close):
    with pytest.raises(ValueError):
        trend_ok(close, **kwargs)
