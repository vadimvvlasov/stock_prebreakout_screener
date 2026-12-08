"""Tests for the relative strength line features."""

import numpy as np
import pytest

from screener.features.relative_strength_line import relative_strength_line

N = 52
BASE = 13


def _ones(n=N):
    return np.ones(n)


def _benches(etf=None):
    etf = _ones() if etf is None else etf
    return {"spy": etf, "sector": etf.copy(), "industry": etf.copy()}


def _stock_with_last(last, top=100.0, n=N):
    """Weekly closes at ``top`` with the last week at ``last`` (ETF = 1)."""
    s = np.full(n, top)
    s[-1] = last
    return s


def _run(stock, benches=None, base=BASE, **kw):
    return relative_strength_line(
        stock, _benches() if benches is None else benches, base, **kw
    )


# --- distance ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("last", "distance", "ok", "bonus"),
    [
        (100.0, 0.0, True, True),  # at the maximum: (100-100)/100
        (95.0, 0.05, True, True),  # exactly 5%: (100-95)/100
        (94.99, 0.0501, True, False),  # just beyond 5%
        (90.0, 0.10, True, False),  # exactly 10%: (100-90)/100
        (89.9, 0.101, False, False),  # beyond 10%
    ],
)
def test_distance_thresholds_are_inclusive(last, distance, ok, bonus):
    c = _run(_stock_with_last(last)).benchmarks["spy"]
    assert c.distance == pytest.approx(distance)
    assert c.distance_ok is ok
    assert c.bonus is bonus


def test_distance_uses_maximum_of_last_52_weeks_only():
    # Older week 0 (200) is outside a 53-week series' 52-week window.
    stock = np.full(53, 100.0)
    stock[0] = 200.0
    c = _run(stock, {"spy": np.ones(53), "sector": np.ones(53)}).benchmarks["spy"]
    assert c.distance == 0.0


def test_distance_uses_ratio_not_stock_price():
    # Stock flat at 100, ETF falls 100 -> 50: ratio rises to its max (2.0).
    etf = np.linspace(100.0, 50.0, N)
    c = _run(np.full(N, 100.0), _benches(etf)).benchmarks["spy"]
    assert c.distance == 0.0


# --- slope ------------------------------------------------------------------


def test_slope_flat_ratio_is_zero_and_passes():
    # log(1) = 0 at every week: slope 0.
    c = _run(np.full(N, 50.0)).benchmarks["spy"]
    assert c.slope == pytest.approx(0.0, abs=1e-12)
    assert c.slope_ok is True


def test_slope_rising_ratio_is_positive_and_passes():
    # log ratio = 0.01 * i: slope 0.01 per week.
    c = _run(np.exp(0.01 * np.arange(N))).benchmarks["spy"]
    assert c.slope == pytest.approx(0.01)
    assert c.slope_ok is True


def test_slope_falling_ratio_is_negative_and_fails():
    # log ratio = -0.01 * i: slope -0.01 per week.
    c = _run(np.exp(-0.01 * np.arange(N))).benchmarks["spy"]
    assert c.slope == pytest.approx(-0.01)
    assert c.slope_ok is False
    assert c.passed is False


def test_slope_uses_only_base_weeks():
    # Fall for 39 weeks, then flat for the 13-week base: base slope is 0.
    y = np.concatenate([-0.01 * np.arange(39), np.full(13, -0.38)])
    c = _run(np.exp(y)).benchmarks["spy"]
    assert c.slope == pytest.approx(0.0, abs=1e-12)


def test_slope_short_dip_with_positive_overall_slope_passes():
    # log ratio over 13 weeks: [0,1,2,3,4,5,1,2,3,4,5,6,7] (dip 5 -> 1).
    # x centred = i - 6, sum(x^2) = 182, sum(x*y) = -35 + 112 = 77.
    y = np.array([0, 1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6, 7], dtype=float)
    stock = np.concatenate([np.full(N - 13, 1.0), np.exp(y * 0.01)])
    c = _run(stock).benchmarks["spy"]
    assert c.slope == pytest.approx(0.01 * 77 / 182)
    assert c.slope_ok is True


def test_slope_tolerance_boundary():
    stock = np.exp(-0.01 * np.arange(N))
    s = _run(stock).benchmarks["spy"].slope
    tol = -s  # slope sits exactly at -tolerance
    assert _run(stock, tolerance=tol).benchmarks["spy"].slope_ok is True
    below = float(np.nextafter(tol, 0.0))  # -tolerance one step above slope
    assert _run(stock, tolerance=below).benchmarks["spy"].slope_ok is False
    above = float(np.nextafter(tol, 1.0))  # one step looser
    assert _run(stock, tolerance=above).benchmarks["spy"].slope_ok is True


@pytest.mark.parametrize("tol", [-0.1, float("nan"), float("inf")])
def test_tolerance_invalid_raises(tol):
    with pytest.raises(ValueError):
        _run(_ones(), tolerance=tol)


# --- combination ------------------------------------------------------------


def test_all_benchmarks_pass_gives_passed():
    r = _run(np.exp(0.01 * np.arange(N)))
    assert r.passed is True
    assert r.stock_valid is True
    c = r.benchmarks["sector"]
    assert (c.status, c.distance_ok, c.slope_ok, c.bonus, c.passed) == (
        "ok",
        True,
        True,
        True,
        True,
    )


def test_one_benchmark_fails_fails_overall():
    benches = _benches()
    benches["sector"] = np.exp(0.02 * np.arange(N))  # ETF outruns stock
    r = _run(np.exp(0.01 * np.arange(N)), benches)
    assert r.benchmarks["spy"].passed is True
    assert r.benchmarks["sector"].passed is False
    assert r.passed is False


def test_industry_not_supplied_is_unavailable_and_does_not_fail():
    benches = _benches()
    benches["industry"] = None
    r = _run(np.exp(0.01 * np.arange(N)), benches)
    c = r.benchmarks["industry"]
    assert c.status == "unavailable"
    assert (c.distance, c.slope, c.passed) == (None, None, False)
    assert r.passed is True


def test_industry_missing_key_is_unavailable():
    r = _run(np.exp(0.01 * np.arange(N)), {"spy": _ones(), "sector": _ones()})
    assert r.benchmarks["industry"].status == "unavailable"
    assert r.passed is True


@pytest.mark.parametrize("missing", ["spy", "sector"])
def test_mandatory_not_supplied_is_unavailable_and_fails(missing):
    benches = _benches()
    benches[missing] = None
    r = _run(np.exp(0.01 * np.arange(N)), benches)
    assert r.benchmarks[missing].status == "unavailable"
    assert r.passed is False


# --- edge cases -------------------------------------------------------------


def test_fewer_than_52_weeks_is_invalid():
    n = 51
    r = _run(np.full(n, 100.0), {"spy": np.ones(n), "sector": np.ones(n)})
    assert r.stock_valid is False
    assert r.benchmarks["spy"].status == "invalid"
    assert r.passed is False


@pytest.mark.parametrize("base", [12, 53, 0, -1])
def test_base_length_out_of_range_is_invalid(base):
    r = _run(np.exp(0.01 * np.arange(N)), base=base)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.benchmarks["spy"].distance is None
    assert r.passed is False


@pytest.mark.parametrize("base", [13, 52])
def test_base_length_limits_are_valid(base):
    r = _run(np.exp(0.01 * np.arange(N)), base=base)
    assert r.benchmarks["spy"].status == "ok"
    assert r.passed is True


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0.0, -1.0])
def test_bad_etf_close_in_window_is_invalid(bad):
    etf = _ones()
    etf[-30] = bad  # inside the 52-week window, outside the 13-week base
    benches = _benches()
    benches["spy"] = etf
    r = _run(np.exp(0.01 * np.arange(N)), benches)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.benchmarks["spy"].passed is False
    assert r.passed is False


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0.0, -1.0])
def test_bad_stock_close_in_window_gives_no_numbers(bad):
    stock = np.exp(0.01 * np.arange(N))
    stock[-30] = bad
    r = _run(stock)
    assert r.stock_valid is False
    assert r.passed is False
    for c in r.benchmarks.values():
        assert c.status == "invalid"
        assert (c.distance, c.slope) == (None, None)
        assert (c.distance_ok, c.slope_ok, c.bonus, c.passed) == (
            False,
            False,
            False,
            False,
        )


def _bad_stock(bad=np.nan):
    stock = np.exp(0.01 * np.arange(N))
    stock[-30] = bad  # inside the 52-week window
    return stock


@pytest.mark.parametrize("missing", ["spy", "sector", "industry"])
@pytest.mark.parametrize("how", ["none", "absent"])
def test_bad_stock_benchmark_not_supplied_stays_unavailable(missing, how):
    benches = _benches()
    if how == "none":
        benches[missing] = None
    else:
        del benches[missing]
    r = _run(_bad_stock(), benches)
    assert r.benchmarks[missing].status == "unavailable"
    others = {k for k in ("spy", "sector", "industry") if k != missing}
    assert {r.benchmarks[k].status for k in others} == {"invalid"}
    assert r.passed is False


def test_bad_stock_unusable_etf_stays_invalid():
    etf = _ones()
    etf[-20] = np.nan  # ETF itself unusable inside the window
    benches = _benches()
    benches["sector"] = etf
    r = _run(_bad_stock(), benches)
    assert r.benchmarks["sector"].status == "invalid"
    assert r.benchmarks["sector"].passed is False
    assert r.passed is False


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0.0, -1.0])
@pytest.mark.parametrize("base", [BASE, 52])
@pytest.mark.parametrize(
    "benches",
    [
        _benches(),
        {"spy": _ones(), "sector": None},
        {"spy": np.where(np.arange(N) == 40, np.nan, 1.0), "sector": _ones()},
    ],
    ids=["all_usable", "sector_none_industry_absent", "spy_unusable"],
)
def test_bad_stock_never_reports_ok(bad, base, benches):
    r = _run(_bad_stock(bad), benches, base=base)
    assert r.stock_valid is False
    assert all(c.status != "ok" for c in r.benchmarks.values())


def test_bad_value_outside_window_is_ignored():
    stock = np.exp(0.01 * np.arange(N + 5))
    stock[2] = np.nan  # older than the 52-week window
    benches = {k: np.ones(N + 5) for k in ("spy", "sector", "industry")}
    r = _run(stock, benches)
    assert r.stock_valid is True
    assert r.passed is True


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        _run(_ones(), {"spy": np.ones(N + 1), "sector": _ones()})


def test_two_dimensional_input_raises():
    with pytest.raises(ValueError):
        _run(np.ones((N, 2)))
    with pytest.raises(ValueError):
        _run(_ones(), {"spy": np.ones((N, 2)), "sector": _ones()})


def test_base_longer_than_52_uses_last_52_for_maximum():
    # Base 52 on a 60-week series: max over last 52 weeks, slope over 52.
    stock = np.full(60, 100.0)
    stock[0] = 500.0  # outside both windows
    n = 60
    r = _run(stock, {"spy": np.ones(n), "sector": np.ones(n)}, base=52)
    c = r.benchmarks["spy"]
    assert c.distance == 0.0
    assert c.slope == pytest.approx(0.0, abs=1e-12)


def test_no_look_ahead_appending_later_weeks_keeps_result():
    stock = np.exp(0.01 * np.arange(N + 4))
    stock[-4:] *= 0.1  # crash in weeks appended later
    etf = np.ones(N + 4)

    def at(end):
        # The decision week is the last week of the data handed in.
        return relative_strength_line(
            stock[:end], {"spy": etf[:end], "sector": etf[:end]}, BASE
        )

    prefix = at(N)
    extended = at(N + 4)
    # Week t = N-1 evaluated on the extended data, cut at t, is unchanged.
    assert at(N) == prefix
    assert prefix.passed is True
    # The appended crash is visible only when those weeks are passed in, so
    # the prefix result cannot have been influenced by them.
    assert extended.passed is False
    # Each earlier week keeps its result whether or not later weeks exist.
    for end in range(N - 3, N + 1):
        full = relative_strength_line(
            stock[:end].copy(), {"spy": etf[:end].copy()}, BASE
        )
        assert full == relative_strength_line(
            stock[: N + 4][:end], {"spy": etf[: N + 4][:end]}, BASE
        )
