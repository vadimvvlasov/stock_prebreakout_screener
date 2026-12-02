"""Tests for the prior impulse detector."""

import dataclasses

import numpy as np
import pytest

from screener.features.prior_impulse import PriorImpulse, detect_prior_impulse

N = 60


def _series(n=N, high_period=5, low_period=5):
    """One-ticker hand-built uptrend, shape (1, n).

    close[t] = 100 + 2t, a linear ramp: above a rising 30-week SMA from week 33.
    A swing high is a spike at weeks t % high_period == 0: high = close + 5,
    which beats close[t+2] = close + 4 and every other neighbour.
    A swing low is a dip at weeks t % low_period == 2: low = close - 7, below
    every neighbour (the nearest neighbour is close - 5).
    Other weeks: high = close, low = close - 1. So swing highs sit at
    multiples of 5, swing lows at 5k + 2, both strictly rising.
    """
    t = np.arange(n, dtype=float)
    close = 100.0 + 2.0 * t
    high = close + np.where(t % high_period == 0, 5.0, 0.0)
    low = close - np.where(t % low_period == 2, 7.0, 1.0)
    return high[None, :], low[None, :], close[None, :]


def _detect(arrays, b, **kwargs):
    high, low, close = arrays
    return detect_prior_impulse(high, low, close, np.array([b]), **kwargs)


def _assert_not_qualified(res, row=0):
    assert not res.qualified[row]
    assert res.start_idx[row] == -1
    assert res.end_idx[row] == -1
    assert res.length[row] == -1
    assert res.n_swing_highs[row] == 0
    assert res.n_swing_lows[row] == 0
    for name in (
        "first_swing_high",
        "last_swing_high",
        "first_swing_low",
        "last_swing_low",
    ):
        assert np.isnan(getattr(res, name)[row])


def test_detect_hand_computed_example_returns_longest_window_26():
    # b = 50, so e = 49. Swing highs at 0, 5, ..., known if i + 2 <= 49, i.e.
    # i <= 45 (confirm 47). Swing lows at 2, 7, ..., 47 (confirm 49).
    # L = 26 gives s = 24; points with extreme_idx >= 24:
    # highs 25, 30, 35, 40, 45 -> prices 100 + 2i + 5 = 155 ... 195 (rising),
    # lows 27, 32, 37, 42, 47 -> prices 100 + 2j - 7 = 147 ... 187 (rising).
    # trend_ok[49] is True on the ramp, so L = 26 qualifies and is the longest.
    res = _detect(_series(), 50)
    assert res.qualified[0]
    assert (res.start_idx[0], res.end_idx[0], res.length[0]) == (24, 49, 26)
    assert (res.n_swing_highs[0], res.n_swing_lows[0]) == (5, 5)
    assert res.first_swing_high[0] == 155.0
    assert res.last_swing_high[0] == 195.0
    assert res.first_swing_low[0] == 147.0
    assert res.last_swing_low[0] == 187.0
    assert res.base_start[0] == 50


def test_detect_result_is_frozen_dataclass_of_parallel_arrays():
    res = _detect(_series(), 50)
    assert isinstance(res, PriorImpulse)
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.qualified = np.zeros(1, dtype=bool)  # type: ignore[misc]
    assert res.qualified.dtype == bool
    assert res.length.dtype == np.int64


def _with_spike(p):
    high, low, close = _series()
    high[0, p] = 500.0  # taller than any later swing high: windows with p fail (d)
    return high, low, close


@pytest.mark.parametrize(
    ("p", "e", "expected"),
    [
        # Windows qualify when s > p, i.e. L <= e - p. Spike at p = 35.
        (35, 47, None),  # e - p = 12: only L = 12 would qualify, below min_weeks
        (35, 48, 13),  # e - p = 13
        (35, 49, 14),  # e - p = 14
    ],
)
def test_detect_spike_limits_windows_to_those_after_it_boundary_lengths(p, e, expected):
    res = _detect(_with_spike(p), e + 1)
    if expected is None:
        _assert_not_qualified(res)
    else:
        assert res.qualified[0]
        assert res.length[0] == expected


def test_detect_lengths_13_to_20_qualify_returns_20():
    # Spike at 29, e = 49: s > 29 means L <= 20.
    res = _detect(_with_spike(29), 50)
    assert res.length[0] == 20
    assert res.start_idx[0] == 30


def test_detect_all_lengths_qualify_returns_26():
    assert _detect(_series(), 50).length[0] == 26


def test_detect_max_weeks_above_26_override_returns_27_and_default_caps_at_26():
    arrays = _series()
    assert _detect(arrays, 50).length[0] == 26
    assert _detect(arrays, 50, max_weeks=27).length[0] == 27


def test_detect_min_weeks_override_allows_shorter_window():
    res = _detect(_with_spike(35), 48, min_weeks=12)  # e = 47, only L <= 12
    assert res.length[0] == 12


@pytest.mark.parametrize(
    ("b", "expected"),
    [
        (33, False),  # e = 32: SMA not rising yet
        (34, True),  # e = 33: first week trend_ok can be True
    ],
)
def test_detect_trend_boundary_week_33(b, expected):
    assert bool(_detect(_series(), b).qualified[0]) is expected


def test_detect_trend_boundary_first_valid_window_is_26_at_e_33():
    # e = 33: s = 8, highs 10..30, lows 12..32, all rising.
    res = _detect(_series(), 34)
    assert res.length[0] == 26
    assert res.start_idx[0] == 8


@pytest.mark.parametrize("b", [0, 1, 12])
def test_detect_insufficient_history_before_base_not_qualified(b):
    _assert_not_qualified(_detect(_series(), b))


@pytest.mark.parametrize("n", [0, 1, 20, 29])
def test_detect_series_shorter_than_30_weeks_not_qualified(n):
    res = _detect(_series(n), n)
    _assert_not_qualified(res)


def test_detect_empty_weeks_axis_all_false():
    empty = np.empty((2, 0))
    res = detect_prior_impulse(empty, empty, empty, np.zeros(2, dtype=np.int64))
    assert res.qualified.tolist() == [False, False]
    assert res.length.tolist() == [-1, -1]


def test_detect_downtrend_not_qualified():
    t = np.arange(N, dtype=float)
    close = (400.0 - 2.0 * t)[None, :]
    _assert_not_qualified(_detect((close + 1, close - 1, close), 50))


def test_detect_flat_series_not_qualified():
    close = np.full((1, N), 100.0)
    _assert_not_qualified(_detect((close + 1, close - 1, close), 50))


def test_detect_only_trend_fails_not_qualified():
    # Swing structure is rising, but close falls below its 30-week SMA.
    high, low, close = _series()
    close = np.linspace(1000.0, 500.0, N)[None, :]
    close = np.minimum(close, low - 0.0)  # keep close positive and <= high
    close = np.full_like(close, 50.0)  # far below SMA of ramp? SMA is ~150 here
    _assert_not_qualified(_detect((high, low, close), 50))


def test_detect_only_swing_highs_fail_not_qualified():
    # Spikes at multiples of 5 fall over time: 500 - 5t, still swing highs.
    high, low, close = _series()
    t = np.arange(N)
    spikes = t % 5 == 0
    high[0, spikes] = 1000.0 - 5.0 * t[spikes]
    _assert_not_qualified(_detect((high, low, close), 50))


def test_detect_only_swing_lows_fail_not_qualified():
    # Dips at 5k + 2 get deeper over time: 90 - 1.5 j... stays positive and falling.
    high, low, close = _series()
    t = np.arange(N)
    dips = t % 5 == 2
    low[0, dips] = 95.0 - 1.5 * t[dips]  # 5 -> 92.. j=47: 24.5, all > 0, falling
    _assert_not_qualified(_detect((high, low, close), 50))


def test_detect_equal_swing_highs_tie_is_not_rising():
    high, low, close = _series()
    high[0, np.arange(N) % 5 == 0] = 300.0
    _assert_not_qualified(_detect((high, low, close), 50))


def test_detect_equal_swing_lows_tie_is_not_rising():
    high, low, close = _series()
    low[0, np.arange(N) % 5 == 2] = 20.0
    _assert_not_qualified(_detect((high, low, close), 50))


def test_detect_close_equal_to_sma_is_not_above():
    close = np.full((1, N), 100.0)
    high, low, _ = _series()
    _assert_not_qualified(_detect((high, low, close), 50))


@pytest.mark.parametrize(
    ("period", "expected"),
    [(5, True), (10, False)],
)
def test_detect_swing_high_count_two_qualifies_one_does_not(period, expected):
    # min = max = 10, e = 44: window 35..44, highs need extreme_idx in 35..42.
    # period 5: highs 35, 40 (2). period 10: only 40 (1).
    # Lows (period 5): 37, 42 (2), so only the high count varies.
    arrays = _series(high_period=period)
    assert (
        bool(_detect(arrays, 45, min_weeks=10, max_weeks=10).qualified[0]) is expected
    )


@pytest.mark.parametrize(
    ("period", "expected"),
    [(5, True), (10, False)],
)
def test_detect_swing_low_count_two_qualifies_one_does_not(period, expected):
    # Same window 35..44; lows at 5k+2: period 5 gives 37, 42; period 10
    # gives only 42.
    arrays = _series(low_period=period)
    assert (
        bool(_detect(arrays, 45, min_weeks=10, max_weeks=10).qualified[0]) is expected
    )


def test_detect_swing_count_in_chosen_window_counts_only_window_points():
    # Spike at 29 (500) beats high[30], so 30 stops being a swing high. Window
    # 30..49 (L = 20): highs 35, 40, 45 (3), lows 32, 37, 42, 47 (4).
    res = _detect(_with_spike(29), 50)
    assert (res.n_swing_highs[0], res.n_swing_lows[0]) == (3, 4)


def _corrupt(arrays, which, week, value):
    arrays = tuple(a.copy() for a in arrays)
    arrays[which][0, week] = value
    return arrays


@pytest.mark.parametrize("which", [0, 1])
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf, 0.0, -5.0])
def test_detect_invalid_price_inside_window_disqualifies_only_that_window(which, value):
    # Bad value at week 26, e = 49: windows with s <= 26 (L >= 24) are invalid.
    # s = 27 (L = 23) has highs 30..45 and lows 32..47 and still qualifies.
    res = _detect(_corrupt(_series(), which, 26, value), 50)
    assert res.qualified[0]
    assert res.length[0] == 23


def test_detect_high_below_low_inside_window_disqualifies_only_that_window():
    arrays = _series()
    bad = _corrupt(arrays, 0, 26, arrays[1][0, 26] - 0.5)
    res = _detect(bad, 50)
    assert res.length[0] == 23


@pytest.mark.parametrize("which", [0, 1, 2])
@pytest.mark.parametrize("value", [np.nan, np.inf, 0.0, -1.0])
def test_detect_invalid_price_at_window_end_disqualifies_every_window(which, value):
    res = _detect(_corrupt(_series(), which, 49, value), 50)
    _assert_not_qualified(res)


def test_detect_nan_close_inside_window_not_qualified_while_sma_is_nan():
    # NaN close at 26 makes the SMA at e = 49 NaN (window 20..49): trend fails.
    _assert_not_qualified(_detect(_corrupt(_series(), 2, 26, np.nan), 50))


def test_detect_nan_is_never_filled():
    arrays = _corrupt(_series(), 0, 26, np.nan)
    assert np.isnan(arrays[0][0, 26])
    _detect(arrays, 50)
    assert np.isnan(arrays[0][0, 26])


def _same(a, b):
    for f in dataclasses.fields(PriorImpulse):
        np.testing.assert_array_equal(getattr(a, f.name), getattr(b, f.name))


def test_detect_truncating_arrays_at_base_start_gives_identical_result():
    high, low, close = _series()
    full = _detect((high, low, close), 50)
    cut = _detect((high[:, :50], low[:, :50], close[:, :50]), 50)
    assert full.qualified[0]
    _same(full, cut)


def test_detect_changing_weeks_from_base_start_gives_identical_result():
    high, low, close = _series()
    expected = _detect((high, low, close), 50)
    h2, l2, c2 = high.copy(), low.copy(), close.copy()
    h2[:, 50:] = np.nan
    l2[:, 50:] = 1.0
    c2[:, 50:] = -3.0
    _same(expected, _detect((h2, l2, c2), 50))


def test_detect_appending_later_weeks_gives_identical_result():
    h, lo, c = _series(N)
    h2, l2, c2 = _series(N + 20)
    _same(_detect((h, lo, c), 50), _detect((h2, l2, c2), 50))


def test_detect_rows_are_independent():
    high, low, close = _series()
    stack = [np.vstack([x, x]) for x in (high, low, close)]
    base = np.array([50, 50])
    before = detect_prior_impulse(*stack, base)
    stack[0][1, :] = np.nan
    after = detect_prior_impulse(*stack, base)
    assert before.qualified.tolist() == [True, True]
    assert after.qualified.tolist() == [True, False]
    assert after.length[0] == before.length[0] == 26
    assert after.first_swing_high[0] == before.first_swing_high[0] == 155.0


def test_detect_rows_use_their_own_base_start():
    high, low, close = _series()
    stack = [np.vstack([x, x]) for x in (high, low, close)]
    res = detect_prior_impulse(*stack, np.array([34, 50]))
    assert res.end_idx.tolist() == [33, 49]
    assert res.start_idx.tolist() == [8, 24]


@pytest.mark.parametrize("b", [0, N])
def test_detect_base_start_at_range_ends_is_accepted(b):
    res = _detect(_series(), b)
    assert bool(res.qualified[0]) is (b == N)


@pytest.mark.parametrize("b", [-1, N + 1])
def test_detect_base_start_out_of_range_raises(b):
    with pytest.raises(ValueError, match="base_start"):
        _detect(_series(), b)


def test_detect_base_start_wrong_shape_raises():
    high, low, close = _series()
    with pytest.raises(ValueError, match="base_start"):
        detect_prior_impulse(high, low, close, np.array([50, 50]))


def test_detect_base_start_float_dtype_raises():
    high, low, close = _series()
    with pytest.raises(ValueError, match="integer"):
        detect_prior_impulse(high, low, close, np.array([50.0]))


def test_detect_non_2d_input_raises():
    high, low, close = _series()
    with pytest.raises(ValueError, match="2-D"):
        detect_prior_impulse(high[0], low[0], close[0], np.array([50]))


def test_detect_shape_mismatch_raises():
    high, low, close = _series()
    with pytest.raises(ValueError, match="shape mismatch"):
        detect_prior_impulse(high[:, :-1], low, close, np.array([50]))


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"min_weeks": 0}, "min_weeks"),
        ({"min_weeks": 10, "max_weeks": 9}, "max_weeks"),
    ],
)
def test_detect_invalid_lengths_raise(kwargs, match):
    with pytest.raises(ValueError, match=match):
        _detect(_series(), 50, **kwargs)
