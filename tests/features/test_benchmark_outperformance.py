"""Tests for the benchmark outperformance check."""

import numpy as np
import pytest

from screener.features.benchmark_outperformance import benchmark_outperformance

N = 253  # sessions needed for the 252-session horizon


def _series(close_t, close_6m, close_12m, n=N):
    """Series of n sessions with chosen closes at t, t-126, t-252 (others 100)."""
    s = np.full(n, 100.0)
    s[-1] = close_t
    s[-1 - 126] = close_6m
    s[-1 - 252] = close_12m
    return s


# Benchmark: 6m return 0.10 (110/100... uses 100 -> 110), 12m return 0.20.
def _bench():
    return _series(120.0, 100.0, 100.0) * 1.0  # 6m: 120/100-1 = 0.2, 12m: 0.2


def _stock(r6, r12):
    return _series(100.0 * (1 + r12), 100.0 * (1 + r12) / (1 + r6), 100.0)


def _all(bench):
    return {"spy": bench, "sector": bench.copy(), "industry": bench.copy()}


def test_beats_all_benchmarks_passes_with_margins():
    # bench returns 0.2 / 0.2; stock 0.5 / 0.5 -> margins 0.3 each.
    r = benchmark_outperformance(_stock(0.5, 0.5), _all(_bench()))
    assert r.passed is True
    assert r.passed_by_horizon == {126: True, 252: True}
    assert r.benchmarks["spy"].status == "ok"
    assert r.benchmarks["spy"].returns[126] == pytest.approx(0.2)
    assert r.benchmarks["spy"].margins[252] == pytest.approx(0.3)
    assert r.stock_returns[126] == pytest.approx(0.5)


def test_loses_one_horizon_fails_that_horizon_only():
    # 12m margin = 0.1 - 0.2 < 0; 6m margin = 0.5 - 0.2 > 0.
    r = benchmark_outperformance(_stock(0.5, 0.1), _all(_bench()))
    assert r.passed is False
    assert r.passed_by_horizon == {126: True, 252: False}


def test_loses_one_benchmark_fails():
    benches = _all(_bench())
    benches["sector"] = _series(200.0, 100.0, 100.0)  # returns 1.0 / 1.0
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.passed is False
    assert r.benchmarks["spy"].passed_by_horizon == {126: True, 252: True}
    assert r.benchmarks["sector"].passed_by_horizon == {126: False, 252: False}


def test_margin_exactly_zero_fails():
    # Same returns exactly: stock equals benchmark series.
    r = benchmark_outperformance(_bench(), _all(_bench()))
    assert r.benchmarks["spy"].margins == {126: 0.0, 252: 0.0}
    assert r.passed is False


def test_margin_just_above_zero_passes():
    stock = _series(120.01, 100.0, 100.0)  # 0.2001 vs 0.2
    r = benchmark_outperformance(stock, _all(_bench()))
    assert r.passed is True


def test_industry_not_supplied_is_unavailable_and_does_not_fail():
    benches = _all(_bench())
    benches["industry"] = None
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks["industry"].status == "unavailable"
    assert r.benchmarks["industry"].margins == {126: None, 252: None}
    assert r.passed is True


def test_industry_key_absent_is_unavailable_and_does_not_fail():
    benches = {"spy": _bench(), "sector": _bench()}
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks["industry"].status == "unavailable"
    assert r.passed is True


@pytest.mark.parametrize("missing", ["spy", "sector"])
def test_mandatory_benchmark_missing_fails_and_is_unavailable(missing):
    benches = _all(_bench())
    benches[missing] = None
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks[missing].status == "unavailable"
    assert r.passed is False
    assert r.stock_valid is True


@pytest.mark.parametrize("bad", [np.nan, 0.0, -5.0, np.inf])
@pytest.mark.parametrize("where", ["t", "t-126", "t-252"])
def test_benchmark_bad_close_is_invalid_and_fails(bad, where):
    spy = _bench()
    spy[{"t": -1, "t-126": -127, "t-252": -253}[where]] = bad
    benches = _all(_bench())
    benches["spy"] = spy
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.benchmarks["spy"].returns == {126: None, 252: None}
    assert r.passed is False


def test_nan_elsewhere_in_benchmark_is_ignored_not_filled():
    spy = _bench()
    spy[10] = np.nan
    benches = _all(_bench())
    benches["spy"] = spy
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks["spy"].status == "ok"
    assert r.passed is True


def test_invalid_industry_benchmark_fails_unlike_unavailable():
    benches = _all(_bench())
    benches["industry"][-1] = np.nan
    r = benchmark_outperformance(_stock(0.5, 0.5), benches)
    assert r.benchmarks["industry"].status == "invalid"
    assert r.passed is False


def test_stock_short_history_fails_with_none_margins():
    n = 252
    stock = np.linspace(100, 300, n)
    benches = {k: np.full(n, 100.0) for k in ("spy", "sector")}
    r = benchmark_outperformance(stock, benches)
    assert r.passed is False
    assert r.stock_valid is False
    assert r.benchmarks["spy"].status == "invalid"  # too short as well
    assert r.benchmarks["spy"].margins == {126: None, 252: None}


def test_short_benchmark_history_is_invalid_with_fewer_sessions_than_needed():
    # Same length as stock is required, so a short pair is short for both;
    # stock invalid and margins None, benchmark invalid.
    r = benchmark_outperformance(
        np.ones(200), {"spy": np.ones(200), "sector": np.ones(200)}
    )
    assert r.benchmarks["sector"].status == "invalid"
    assert r.passed is False


@pytest.mark.parametrize("bad", [np.nan, 0.0, -1.0])
@pytest.mark.parametrize("idx", [-1, -253])
def test_stock_bad_close_fails_with_none_margins(bad, idx):
    stock = _stock(0.5, 0.5)
    stock[idx] = bad
    r = benchmark_outperformance(stock, _all(_bench()))
    assert r.passed is False
    assert r.stock_valid is False
    assert r.benchmarks["spy"].margins == {126: None, 252: None}
    assert r.benchmarks["spy"].status == "ok"


def test_shape_mismatch_raises_value_error():
    with pytest.raises(ValueError, match="shape mismatch"):
        benchmark_outperformance(
            _stock(0.5, 0.5), {"spy": np.ones(N + 1), "sector": _bench()}
        )


def test_non_1d_input_raises_value_error():
    with pytest.raises(ValueError, match="1-D"):
        benchmark_outperformance(np.ones((2, N)), _all(_bench()))


def test_no_look_ahead_appending_sessions_keeps_earlier_result():
    rng = np.random.default_rng(7)
    n, t = 400, 300
    stock = 100 + rng.random(n).cumsum()
    spy = 100 + rng.random(n).cumsum() * 0.5
    sec = 100 + rng.random(n).cumsum() * 0.4

    def at(end, s, b1, b2):
        return benchmark_outperformance(
            s[: end + 1], {"spy": b1[: end + 1], "sector": b2[: end + 1]}
        )

    baseline = at(t, stock, spy, sec)
    # Values are those at t, computed independently.
    assert baseline.stock_returns[252] == pytest.approx(stock[t] / stock[t - 252] - 1)
    assert baseline.benchmarks["spy"].margins[126] == pytest.approx(
        (stock[t] / stock[t - 126] - 1) - (spy[t] / spy[t - 126] - 1)
    )

    # Appending sessions moves t: the longer series gives a different result...
    assert at(n - 1, stock, spy, sec) != baseline

    # ...but a series whose sessions after t are replaced (garbage, NaN, huge
    # values), then cut back to t, gives exactly the baseline: nothing after t
    # leaks into the decision at t.
    for tail in (np.nan, 1e12, -5.0):
        s2, b2, c2 = stock.copy(), spy.copy(), sec.copy()
        for arr in (s2, b2, c2):
            arr[t + 1 :] = tail
        assert at(t, s2, b2, c2) == baseline

    # Every earlier decision session t' < n-1 is likewise unaffected by the
    # sessions appended after it.
    for earlier in (260, 280, t):
        assert at(earlier, stock, spy, sec) == benchmark_outperformance(
            stock[: earlier + 1].copy(),
            {"spy": spy[: earlier + 1].copy(), "sector": sec[: earlier + 1].copy()},
        )


def test_custom_horizons_and_mandatory_set_are_respected():
    stock = np.array([100.0, 110.0, 130.0])
    spy = np.array([100.0, 105.0, 120.0])
    r = benchmark_outperformance(
        stock, {"spy": spy}, horizons=(1, 2), mandatory=("spy",), optional=()
    )
    # 1-session: 130/110-1=0.18182 vs 120/105-1=0.142857; 2-session: 0.3 vs 0.2.
    assert r.passed is True
    assert r.benchmarks["spy"].margins[2] == pytest.approx(0.1)


def test_invalid_horizons_raise():
    with pytest.raises(ValueError, match="horizons"):
        benchmark_outperformance(np.ones(5), {}, horizons=(0,))
