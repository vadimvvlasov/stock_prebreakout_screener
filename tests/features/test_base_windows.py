"""Tests for base window enumeration."""

import dataclasses
import warnings

import numpy as np
import pytest

from screener.features.base_windows import BaseWindows, enumerate_base_windows


def _flat(n_weeks, hi=100.0, lo=90.0, tickers=1):
    return (
        np.full((tickers, n_weeks), hi, dtype=float),
        np.full((tickers, n_weeks), lo, dtype=float),
    )


def _col(res, length):
    return int(np.flatnonzero(res.lengths == length)[0])


def _assert_unavailable(res, row, length):
    c = _col(res, length)
    assert not res.valid[row, c]
    assert not res.eligible[row, c]
    assert res.start_idx[row, c] == -1
    assert np.isnan(res.highest_high[row, c])
    assert np.isnan(res.lowest_low[row, c])
    assert np.isnan(res.depth[row, c])


def test_enumerate_default_lengths_are_13_to_52_in_order():
    res = enumerate_base_windows(*_flat(60))
    assert res.lengths.tolist() == list(range(13, 53))
    assert res.lengths.size == 40
    assert res.valid.shape == (1, 40)


def test_enumerate_lengths_12_and_53_absent():
    res = enumerate_base_windows(*_flat(60))
    assert 12 not in res.lengths
    assert 53 not in res.lengths


def test_enumerate_custom_min_max_weeks_honoured():
    res = enumerate_base_windows(*_flat(20), min_weeks=3, max_weeks=5)
    assert res.lengths.tolist() == [3, 4, 5]
    assert res.start_idx[0].tolist() == [17, 16, 15]


def test_enumerate_window_is_last_l_rows_including_decision_week():
    # high ramps 1..20, low = high - 0.5. Window L covers the last L weeks,
    # so HH = 20 (decision week), LL = (20 - L + 1) - 0.5.
    high = np.arange(1.0, 21.0)[None, :]
    low = high - 0.5
    res = enumerate_base_windows(high, low, min_weeks=3, max_weeks=5)
    assert res.highest_high[0].tolist() == [20.0, 20.0, 20.0]
    assert res.lowest_low[0].tolist() == [17.5, 16.5, 15.5]
    assert res.start_idx[0].tolist() == [17, 16, 15]


def test_enumerate_result_is_frozen_dataclass_with_parallel_arrays():
    res = enumerate_base_windows(*_flat(60, tickers=2))
    assert isinstance(res, BaseWindows)
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.valid = res.valid  # type: ignore[misc]
    for name in (
        "start_idx",
        "highest_high",
        "lowest_low",
        "depth",
        "valid",
        "eligible",
    ):
        assert getattr(res, name).shape == (2, 40)


# Hand-computed with HH=100 (single flat window): depth = (100 - LL) / 100.
#   LL=74.99 -> 0.2501 > 0.25 ineligible
#   LL=75.00 -> 0.25 exactly, eligible
#   LL=75.01 -> 0.2499 < 0.25 eligible
@pytest.mark.parametrize(
    ("ll", "eligible"),
    [(74.99, False), (75.0, True), (75.01, True)],
)
def test_enumerate_depth_boundary_at_25_percent(ll, eligible):
    res = enumerate_base_windows(
        *_flat(13, hi=100.0, lo=ll), min_weeks=13, max_weeks=13
    )
    assert res.valid[0, 0]
    assert bool(res.eligible[0, 0]) is eligible
    assert res.depth[0, 0] == pytest.approx((100.0 - ll) / 100.0)


def test_enumerate_depth_exactly_25_percent_is_exact_fraction():
    res = enumerate_base_windows(*_flat(13, hi=100.0, lo=75.0))
    assert res.depth[0, 0] == 0.25
    assert res.eligible[0, 0]


def test_enumerate_ineligible_windows_are_listed_with_depth():
    # Window of 13: HH 100, LL 50, depth 0.5, ineligible but present.
    res = enumerate_base_windows(*_flat(13, hi=100.0, lo=50.0))
    assert res.valid[0, 0]
    assert not res.eligible[0, 0]
    assert res.depth[0, 0] == 0.5
    assert res.lengths[0] == 13


def test_enumerate_custom_max_depth_honoured():
    res = enumerate_base_windows(*_flat(13, hi=100.0, lo=90.0), max_depth=0.10)
    assert res.eligible[0, 0]  # depth 0.1 exactly
    res = enumerate_base_windows(*_flat(13, hi=100.0, lo=89.0), max_depth=0.10)
    assert not res.eligible[0, 0]  # depth 0.11


def test_enumerate_flat_window_depth_zero_and_eligible():
    res = enumerate_base_windows(*_flat(20, hi=50.0, lo=50.0))
    assert (res.depth[0, :8] == 0.0).all()
    assert res.eligible[0, :8].all()


def test_enumerate_weeks_13_only_13_column_valid():
    res = enumerate_base_windows(*_flat(13))
    assert res.valid[0].tolist() == [True] + [False] * 39
    assert res.start_idx[0, 0] == 0
    _assert_unavailable(res, 0, 14)


def test_enumerate_weeks_12_all_columns_unavailable():
    res = enumerate_base_windows(*_flat(12))
    for length in res.lengths:
        _assert_unavailable(res, 0, int(length))


def test_enumerate_empty_history_all_unavailable_no_exception():
    res = enumerate_base_windows(np.empty((2, 0)), np.empty((2, 0)))
    assert res.valid.shape == (2, 40)
    assert not res.valid.any()
    assert not res.eligible.any()
    assert (res.start_idx == -1).all()
    assert np.isnan(res.depth).all()


def test_enumerate_no_tickers_returns_empty_rows():
    res = enumerate_base_windows(np.empty((0, 60)), np.empty((0, 60)))
    assert res.valid.shape == (0, 40)


def test_enumerate_exactly_52_weeks_52_column_valid_starts_at_zero():
    res = enumerate_base_windows(*_flat(52))
    c = _col(res, 52)
    assert res.valid[0, c]
    assert res.start_idx[0, c] == 0


@pytest.mark.parametrize(
    "bad",
    [np.nan, np.inf, -np.inf, 0.0, -1.0],
)
@pytest.mark.parametrize("field", ["high", "low"])
def test_enumerate_invalid_bar_invalidates_window_no_warning(bad, field):
    high, low = _flat(20)
    (high if field == "high" else low)[0, 10] = bad
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        res = enumerate_base_windows(high, low, min_weeks=3, max_weeks=15)
    # Bar 10 is 9 weeks back (index 19 is the decision week): L > 9 invalid.
    for length in range(3, 10):
        assert res.valid[0, _col(res, length)]
    for length in range(10, 16):
        _assert_unavailable(res, 0, length)


def test_enumerate_high_below_low_bar_invalidates_window():
    high, low = _flat(20, hi=100.0, lo=90.0)
    high[0, 18] = 80.0  # 1 week back, below low 90
    res = enumerate_base_windows(high, low, min_weeks=1, max_weeks=3)
    assert res.valid[0].tolist() == [True, False, False]


def test_enumerate_nan_in_decision_week_invalidates_every_window():
    high, low = _flat(60)
    high[0, -1] = np.nan
    res = enumerate_base_windows(high, low)
    assert not res.valid.any()
    assert not res.eligible.any()


def test_enumerate_invalid_bar_k_weeks_back_only_affects_longer_windows():
    high, low = _flat(60)
    low[0, 60 - 1 - 20] = np.nan  # k = 20 weeks back
    res = enumerate_base_windows(high, low)
    for length in range(13, 21):
        assert res.valid[0, _col(res, length)]
    for length in range(21, 53):
        assert not res.valid[0, _col(res, length)]


def test_enumerate_invalid_bar_outside_window_has_no_effect():
    high, low = _flat(70)
    high[0, 5] = np.nan  # 64 weeks back, outside every window
    res = enumerate_base_windows(high, low)
    assert res.valid.all()
    assert res.highest_high[0, -1] == 100.0


def test_enumerate_rows_are_independent():
    high, low = _flat(60, tickers=2)
    high[1, 30] = np.nan
    both = enumerate_base_windows(high, low)
    alone = enumerate_base_windows(high[:1], low[:1])
    for f in dataclasses.fields(BaseWindows):
        a = getattr(both, f.name)
        b = getattr(alone, f.name)
        if f.name != "lengths":
            a = a[:1]
        np.testing.assert_array_equal(a, b)
    assert both.valid[0].all()
    assert not both.valid[1, _col(both, 40)]


def test_enumerate_no_look_ahead_truncate_and_append():
    rng = np.random.default_rng(7)
    low = rng.uniform(50, 100, size=(3, 90))
    high = low + rng.uniform(0, 20, size=(3, 90))
    high[1, 40] = np.nan
    t = 70
    base = enumerate_base_windows(high[:, :t], low[:, :t])
    # Appended future rows (including garbage) never change the result at t.
    h2, l2 = high.copy(), low.copy()
    h2[:, t:] = np.nan
    l2[:, t:] = 1e9
    for arrs in ((high, low), (h2, l2)):
        # Decision week t-1 of the longer array equals the truncated call.
        trunc = enumerate_base_windows(arrs[0][:, :t], arrs[1][:, :t])
        for f in dataclasses.fields(BaseWindows):
            np.testing.assert_array_equal(getattr(trunc, f.name), getattr(base, f.name))


def test_enumerate_longer_array_decision_week_matches_truncated_call():
    rng = np.random.default_rng(11)
    low = rng.uniform(50, 100, size=(2, 80))
    high = low + rng.uniform(0, 20, size=(2, 80))
    t = 60
    full = enumerate_base_windows(high, low)
    trunc = enumerate_base_windows(high[:, :t], low[:, :t])
    # Same window length, same underlying rows -> same HH/LL/depth, shifted idx.
    np.testing.assert_array_equal(
        trunc.highest_high[:, :1],
        np.max(high[:, t - 13 : t], axis=1, keepdims=True),
    )
    assert full.start_idx[0, 0] == 80 - 13
    assert trunc.start_idx[0, 0] == t - 13


def test_enumerate_inputs_not_mutated():
    high, low = _flat(60)
    high[0, 3] = np.nan
    h0, l0 = high.copy(), low.copy()
    enumerate_base_windows(high, low)
    np.testing.assert_array_equal(high, h0)
    np.testing.assert_array_equal(low, l0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_weeks": 0},
        {"min_weeks": 10, "max_weeks": 9},
        {"max_depth": 0.0},
        {"max_depth": -0.1},
        {"max_depth": float("nan")},
        {"max_depth": float("inf")},
    ],
)
def test_enumerate_bad_parameters_raise_value_error(kwargs):
    with pytest.raises(ValueError):
        enumerate_base_windows(*_flat(60), **kwargs)


def test_enumerate_non_2d_input_raises_value_error():
    with pytest.raises(ValueError, match="2-D"):
        enumerate_base_windows(np.ones(60), np.ones(60))
    with pytest.raises(ValueError, match="2-D"):
        enumerate_base_windows(np.ones((1, 2, 60)), np.ones((1, 2, 60)))


def test_enumerate_shape_mismatch_raises_value_error():
    with pytest.raises(ValueError, match="shape mismatch"):
        enumerate_base_windows(np.ones((1, 60)), np.ones((1, 59)))
