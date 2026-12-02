import numpy as np
import pandas as pd
import pytest

from screener.filters.price_liquidity import (
    average_dollar_volume,
    price_liquidity_filter,
)


def frames(close, volume, tickers=("A",)):
    idx = pd.bdate_range("2024-01-01", periods=len(close))
    c = pd.DataFrame(np.array(close, dtype=object).reshape(len(close), -1), index=idx)
    v = pd.DataFrame(np.array(volume, dtype=object).reshape(len(volume), -1), index=idx)
    c.columns = v.columns = list(tickers)
    return c, v


def flat(n, price=10.0, vol=1_000_000.0):
    return frames([price] * n, [vol] * n)


# Shape validation
def test_different_index_raises():
    c, v = flat(20)
    with pytest.raises(ValueError):
        price_liquidity_filter(c, v.shift(1, freq="D"))


def test_different_columns_raises():
    c, v = flat(20)
    with pytest.raises(ValueError):
        price_liquidity_filter(c, v.rename(columns={"A": "B"}))


def test_unsorted_index_raises():
    c, v = flat(20)
    with pytest.raises(ValueError):
        price_liquidity_filter(c.iloc[::-1], v.iloc[::-1])


def test_duplicate_index_raises():
    c, v = flat(20)
    c.index = v.index = [c.index[0]] * 20
    with pytest.raises(ValueError):
        price_liquidity_filter(c, v)


def test_result_is_bool_without_nan_same_shape():
    c, v = flat(25)
    r = price_liquidity_filter(c, v)
    assert r.dtypes.eq(bool).all()
    assert r.index.equals(c.index) and r.columns.equals(c.columns)


def test_empty_frame_returns_empty_bool_frame():
    c = pd.DataFrame({"A": []}, index=pd.DatetimeIndex([]), dtype=float)
    r = price_liquidity_filter(c, c.copy())
    assert r.shape == (0, 1) and r.dtypes.eq(bool).all()
    assert list(r.columns) == ["A"]


def test_inputs_not_modified():
    c, v = frames([10.0] * 19 + [np.nan], [1e6] * 20)
    c0, v0 = c.copy(), v.copy()
    price_liquidity_filter(c, v)
    pd.testing.assert_frame_equal(c, c0)
    pd.testing.assert_frame_equal(v, v0)


# Price rule
@pytest.mark.parametrize("price,expected", [(5.00, False), (5.01, True), (4.99, False)])
def test_price_boundary(price, expected):
    # volume large enough that liquidity always passes
    c, v = flat(20, price=price, vol=1e9)
    assert bool(price_liquidity_filter(c, v).iloc[-1, 0]) is expected


# Liquidity rule
def test_average_dollar_volume_hand_computed():
    # closes 10 and volumes 1..20 (x100000): dollars = 10*k*1e5; mean k = 10.5 -> 10.5e6
    c, v = frames([10.0] * 20, [k * 100_000 for k in range(1, 21)])
    assert average_dollar_volume(c, v).iloc[-1, 0] == pytest.approx(10_500_000)


@pytest.mark.parametrize(
    "vol,expected",
    [(1_000_000.0, True), (999_999.9, False), (1_000_000.1, True)],
)
def test_liquidity_boundary_at_10m(vol, expected):
    # close 10, constant volume: average = 10 * vol; 10 * 1e6 = 10M exactly
    c, v = flat(20, vol=vol)
    assert bool(price_liquidity_filter(c, v).iloc[-1, 0]) is expected


def test_liquidity_one_cent_below_fails():
    # close 10, 19 days at 1e6 and last day 999_999.9 -> mean = 10M - 0.05
    c, v = frames([10.0] * 20, [1e6] * 19 + [999_999.9])
    assert not price_liquidity_filter(c, v).iloc[-1, 0]


def test_both_tests_needed_on_same_date():
    c, v = frames([4.0] * 20, [1e9] * 20)
    assert not price_liquidity_filter(c, v).iloc[-1, 0]


def test_window_uses_20_rows_ending_at_t():
    # first row huge volume leaves window at row 20 (index 20)
    c, v = frames([10.0] * 21, [1e9] + [1e6] * 20)
    avg = average_dollar_volume(c, v)
    assert avg.iloc[19, 0] == pytest.approx((1e10 + 19 * 1e7) / 20)
    assert avg.iloc[20, 0] == pytest.approx(1e7)


# History
def test_19_rows_false_20_rows_true():
    c, v = flat(20)
    r = price_liquidity_filter(c, v)
    assert not r.iloc[:19, 0].any()
    assert r.iloc[19, 0]
    assert average_dollar_volume(c, v).iloc[:19, 0].isna().all()


def test_only_19_rows_all_false():
    c, v = flat(19)
    assert not price_liquidity_filter(c, v).iloc[:, 0].any()


# Invalid bars
@pytest.mark.parametrize(
    "bad_close,bad_vol",
    [
        (np.nan, 1e6),
        (np.inf, 1e6),
        (-np.inf, 1e6),
        ("x", 1e6),
        (0.0, 1e6),
        (-10.0, 1e6),
        (10.0, np.nan),
        (10.0, np.inf),
        (10.0, "x"),
        (10.0, -1.0),
    ],
)
def test_invalid_bar_fails_window_and_recovers(bad_close, bad_vol):
    n = 45
    close = [10.0] * n
    vol = [1e7] * n
    close[24], vol[24] = bad_close, bad_vol
    c, v = frames(close, vol)
    r = price_liquidity_filter(c, v).iloc[:, 0]
    assert r.iloc[19:24].all()  # before the bad bar
    assert not r.iloc[24:44].any()  # window of 20 rows containing index 24
    assert r.iloc[44]  # recovered when bar leaves the window


def test_zero_volume_is_valid_and_contributes_zero():
    # 19 days at 2e6*10... close 10, vol 1e6 => 10M each; one zero day => mean 9.5M
    c, v = frames([10.0] * 20, [1e6] * 19 + [0.0])
    assert average_dollar_volume(c, v).iloc[-1, 0] == pytest.approx(9_500_000)
    assert not price_liquidity_filter(c, v).iloc[-1, 0]


def test_zero_volume_passes_when_average_still_high():
    # 19 days at 2e6 shares => 20M; one zero => mean 19M >= 10M
    c, v = frames([10.0] * 20, [2e6] * 19 + [0.0])
    assert price_liquidity_filter(c, v).iloc[-1, 0]


def test_nan_not_skipped_in_mean():
    c, v = frames([10.0] * 20, [1e6] * 19 + [np.nan])
    assert np.isnan(average_dollar_volume(c, v).iloc[-1, 0])


def test_all_nan_column_false_and_isolated():
    n = 25
    idx = pd.bdate_range("2024-01-01", periods=n)
    c = pd.DataFrame({"A": [10.0] * n, "B": [np.nan] * n}, index=idx)
    v = pd.DataFrame({"A": [1e6] * n, "B": [np.nan] * n}, index=idx)
    r = price_liquidity_filter(c, v)
    assert not r["B"].any()
    assert r["A"].iloc[19:].all()


# No look-ahead / independence
def test_no_lookahead_truncated_equals_full():
    n = 40
    rng = np.random.default_rng(0)
    c, v = frames(list(rng.uniform(3, 8, n)), list(rng.uniform(5e5, 3e6, n)))
    full = price_liquidity_filter(c, v)
    cut = price_liquidity_filter(c.iloc[:30], v.iloc[:30])
    pd.testing.assert_frame_equal(full.iloc[:30], cut)


def test_changing_later_rows_does_not_change_earlier_result():
    c, v = flat(40)
    base = price_liquidity_filter(c, v)
    c2, v2 = c.copy(), v.copy()
    c2.iloc[30:] = 1.0
    v2.iloc[30:] = 0.0
    changed = price_liquidity_filter(c2, v2)
    pd.testing.assert_frame_equal(base.iloc[:30], changed.iloc[:30])


def test_tickers_independent():
    n = 25
    idx = pd.bdate_range("2024-01-01", periods=n)
    c = pd.DataFrame({"A": [10.0] * n, "B": [10.0] * n}, index=idx)
    v = pd.DataFrame({"A": [1e6] * n, "B": [1e6] * n}, index=idx)
    base = price_liquidity_filter(c, v)
    c2 = c.copy()
    c2["B"] = 1.0
    other = price_liquidity_filter(c2, v)
    pd.testing.assert_series_equal(base["A"], other["A"])
    assert not other["B"].any()


def test_custom_thresholds_and_window():
    c, v = flat(5, price=3.0, vol=100.0)
    r = price_liquidity_filter(c, v, min_price=2, min_avg_dollar_volume=300, window=5)
    assert bool(r.iloc[-1, 0]) and not r.iloc[:4, 0].any()
