"""Tests for benchmark correction detection and the stock resilience test."""

import numpy as np
import pytest

from screener.features.benchmark_corrections import (
    benchmark_corrections,
    detect_corrections,
)
from screener.features.swing_points import KIND_HIGH, KIND_LOW, WIDTH, SwingPoints


def _swings(n, highs=(), lows=()):
    """Hand-placed single-ticker swing points; confirmed WIDTH weeks later."""
    points = sorted([(i, KIND_HIGH) for i in highs] + [(i, KIND_LOW) for i in lows])
    extreme = np.array([p[0] for p in points], dtype=np.int64)
    return SwingPoints(
        ticker=np.zeros(len(points), dtype=np.int64),
        extreme_idx=extreme,
        confirm_idx=extreme + WIDTH,
        kind=np.array([p[1] for p in points], dtype=np.int8),
        price=np.full(len(points), 100.0),
        n_weeks=n,
    )


def _series(n, **weeks):
    """Closes of 100 except the given weeks, e.g. _series(12, w5=92.5)."""
    s = np.full(n, 100.0)
    for key, value in weeks.items():
        s[int(key[1:])] = value
    return s


def _run(stock, bench, swings, **kw):
    return benchmark_corrections(
        stock,
        {"spy": bench, "sector": bench.copy()},
        {"spy": swings, "sector": swings},
        **kw,
    )


# Single correction: peak week 3 (close 100), benchmark falls from week 5, swing
# low at week 8 (confirmed week 10). Benchmark dd = 1 - 90/100 = 0.10.
def _one_correction(drop=92.5, trough=90.0, n=12):
    bench = _series(n, w5=drop, w6=drop, w7=drop, w8=trough)
    return bench, _swings(n, highs=[3], lows=[8])


def test_drop_of_exactly_7_5_percent_starts_correction():
    bench, sw = _one_correction(drop=92.5)  # 100 * 0.925 = 92.5, exactly -7.5%
    found = detect_corrections(bench, sw, 11)
    assert (found[0].peak_week, found[0].start_week, found[0].trough_week) == (3, 5, 8)


def test_drop_of_7_49_percent_does_not_start_correction():
    bench, sw = _one_correction(drop=92.51, trough=92.51)  # -7.49% everywhere
    assert detect_corrections(bench, sw, 11) == ()


def test_drop_of_7_51_percent_starts_correction():
    bench, sw = _one_correction(drop=92.49)
    assert len(detect_corrections(bench, sw, 11)) == 1


@pytest.mark.parametrize(
    ("stock_trough", "expected"),
    [
        (92.0, True),  # dd 0.08 == 0.8 * 0.10, exactly at the limit
        (91.99, False),  # dd 0.0801 just above
        (92.01, True),  # dd 0.0799 just below
    ],
)
def test_stock_drawdown_ratio_boundary(stock_trough, expected):
    bench, sw = _one_correction()
    r = _run(_series(12, w8=stock_trough), bench, sw)
    assert r.benchmarks["spy"].passed is expected
    assert r.passed is expected


def test_benchmark_minus_10_stock_minus_8_passes():
    bench, sw = _one_correction()
    r = _run(_series(12, w8=92.0), bench, sw)
    c = r.benchmarks["spy"].corrections[0]
    assert (c.status, c.passed) == ("tested", True)
    assert c.benchmark_drawdown == pytest.approx(0.10)
    assert c.stock_drawdown == pytest.approx(0.08)


def test_benchmark_minus_15_stock_minus_12_01_fails():
    bench, sw = _one_correction(drop=90.0, trough=85.0)
    r = _run(_series(12, w8=87.99), bench, sw)  # 0.1201 > 0.8 * 0.15 = 0.12
    assert r.benchmarks["spy"].corrections[0].passed is False
    assert r.passed is False


def test_stock_that_gained_during_correction_passes():
    bench, sw = _one_correction()
    r = _run(_series(12, w8=110.0), bench, sw)  # dd = -0.10
    assert r.benchmarks["spy"].corrections[0].stock_drawdown == pytest.approx(-0.10)
    assert r.passed is True


def test_no_correction_is_not_testable_and_not_a_failure():
    n = 12
    r = _run(_series(n), _series(n), _swings(n, highs=[3], lows=[8]))
    spy = r.benchmarks["spy"]
    assert (spy.status, spy.corrections, spy.passed) == ("not_testable", (), True)
    assert (r.testable, r.passed) == (False, True)


def test_two_corrections_are_reported_in_order_and_both_tested():
    # Second peak week 14 (confirmed 16), drop week 17, low week 20 (confirmed 22).
    n = 30
    bench = _series(n, w5=90, w6=90, w7=90, w8=88, w17=90, w18=90, w19=90, w20=88)
    sw = _swings(n, highs=[3, 14], lows=[8, 20])
    stock = _series(n, w8=92.0, w20=92.0)  # dd 0.08 <= 0.8 * 0.12 = 0.096
    r = _run(stock, bench, sw)
    cs = r.benchmarks["spy"].corrections
    assert [(c.peak_week, c.trough_week) for c in cs] == [(3, 8), (14, 20)]
    assert r.benchmarks["spy"].passed is True


def test_stock_failing_second_correction_fails_the_benchmark():
    n = 30
    bench = _series(n, w5=90, w6=90, w7=90, w8=88, w17=90, w18=90, w19=90, w20=88)
    sw = _swings(n, highs=[3, 14], lows=[8, 20])
    stock = _series(n, w8=92.0, w20=89.0)  # second dd 0.11 > 0.096
    r = _run(stock, bench, sw)
    assert [c.passed for c in r.benchmarks["spy"].corrections] == [True, False]
    assert r.benchmarks["spy"].passed is False


def test_higher_swing_high_inside_open_correction_does_not_reset_it():
    n = 14
    bench = _series(n, w5=90, w6=90, w7=101, w8=90, w9=90, w10=88)
    sw = _swings(n, highs=[3, 7], lows=[10])
    found = detect_corrections(bench, sw, 13)
    assert [(c.peak_week, c.trough_week) for c in found] == [(3, 10)]


def test_open_correction_is_ongoing_and_not_tested():
    bench, sw = _one_correction()
    r = _run(_series(12, w8=50.0), bench, sw, t=9)  # low at 8 confirmed only at 10
    spy = r.benchmarks["spy"]
    assert [c.status for c in spy.corrections] == ["ongoing"]
    assert spy.corrections[0].trough_week is None
    assert (spy.status, spy.passed, r.passed, r.testable) == (
        "not_testable",
        True,
        True,
        False,
    )


def test_late_confirmed_low_is_used_from_confirm_week_with_low_week_prices():
    bench, sw = _one_correction()
    bench[10] = 96.0  # confirm-week close must not be used
    stock = _series(12, w8=92.0, w10=70.0)
    before = _run(stock, bench, sw, t=9)
    after = _run(stock, bench, sw, t=10)
    assert before.benchmarks["spy"].corrections[0].status == "ongoing"
    c = after.benchmarks["spy"].corrections[0]
    assert (c.status, c.trough_week) == ("tested", 8)
    assert c.benchmark_drawdown == pytest.approx(0.10)
    assert c.stock_drawdown == pytest.approx(0.08)


def test_appending_later_weeks_does_not_change_earlier_result():
    bench, sw = _one_correction()
    stock = _series(12, w8=92.0)
    short = _run(stock, bench, sw, t=10)
    n = 20
    long_bench = np.concatenate([bench, np.full(n - 12, 60.0)])
    long_stock = np.concatenate([stock, np.full(n - 12, 40.0)])
    long_sw = _swings(n, highs=[3, 12], lows=[8, 15])
    assert _run(long_stock, long_bench, long_sw, t=10) == short


def test_correction_with_trough_confirmed_outside_window_is_excluded():
    n = 17
    bench = _series(n, w5=90, w6=90, w7=90, w8=88)
    sw = _swings(n, highs=[3], lows=[8])  # confirmed week 10
    inside = _run(_series(n), bench, sw, t=11, lookback_weeks=5)
    outside = _run(_series(n), bench, sw, t=16, lookback_weeks=5)
    assert inside.benchmarks["spy"].status == "tested"
    assert outside.benchmarks["spy"].status == "not_testable"
    assert outside.benchmarks["spy"].corrections == ()


def test_missing_mandatory_benchmark_is_unavailable_and_fails():
    bench, sw = _one_correction()
    r = benchmark_corrections(
        _series(12, w8=92.0),
        {"spy": bench, "sector": None},
        {"spy": sw, "sector": None},
    )
    assert r.benchmarks["sector"].status == "unavailable"
    assert r.benchmarks["sector"].passed is False
    assert r.passed is False


def test_missing_optional_industry_benchmark_is_skipped_without_failure():
    bench, sw = _one_correction()
    r = _run(_series(12, w8=92.0), bench, sw)
    assert r.benchmarks["industry"].status == "unavailable"
    assert r.passed is True


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0.0, -5.0])
def test_invalid_stock_close_at_trough_is_invalid_and_fails(bad):
    bench, sw = _one_correction()
    r = _run(_series(12, w8=bad), bench, sw)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.benchmarks["spy"].corrections[0].stock_drawdown is None
    assert r.passed is False


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0.0, -5.0])
def test_invalid_benchmark_close_at_peak_is_invalid_and_fails(bad):
    bench, sw = _one_correction()
    bench[3] = bad
    r = _run(_series(12, w8=92.0), bench, sw)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.passed is False


def test_invalid_benchmark_close_at_trough_is_invalid_and_fails():
    bench, sw = _one_correction()
    bench[8] = np.nan  # weeks 5-7 still start the correction
    r = _run(_series(12), bench, sw)
    assert r.benchmarks["spy"].status == "invalid"
    assert r.passed is False


def test_unequal_length_raises():
    bench, sw = _one_correction()
    with pytest.raises(ValueError, match="shape mismatch"):
        _run(_series(11), bench, sw)


def test_non_1d_series_raises():
    bench, sw = _one_correction()
    with pytest.raises(ValueError, match="1-D"):
        _run(_series(12), bench.reshape(1, -1), sw)


def test_swings_of_other_length_raise():
    bench, _ = _one_correction()
    with pytest.raises(ValueError, match="swings cover"):
        _run(_series(12), bench, _swings(15, highs=[3], lows=[8]))


def test_t_out_of_range_raises():
    bench, sw = _one_correction()
    with pytest.raises(ValueError, match="t must be"):
        _run(_series(12), bench, sw, t=12)
