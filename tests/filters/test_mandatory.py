"""Mandatory filter pipeline (task 45, ADR-016).

Inputs are hand-built feature results for one ticker. Feature dataclasses are
constructed directly so each test controls exactly one flag; the pipeline must
only read those flags, never recompute them.
"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from screener.domain.enums import CheckStatus, MandatoryCheckId
from screener.features.base_windows import UNAVAILABLE, BaseWindows
from screener.features.benchmark_corrections import (
    BenchmarkCorrectionResult,
    CorrectionResult,
    CorrectionsResult,
)
from screener.features.benchmark_outperformance import (
    BenchmarkComparison,
    OutperformanceResult,
)
from screener.features.best_window import BestWindow
from screener.features.price_position import PricePositionResult
from screener.features.prior_impulse import PriorImpulse
from screener.features.relative_strength_line import RsLineComparison, RsLineResult
from screener.features.resistance import Resistance
from screener.features.rising_lows import RisingLows
from screener.filters import mandatory as mandatory_module
from screener.filters.mandatory import (
    MandatoryInputs,
    evaluate_mandatory_checks,
)

C = MandatoryCheckId
S = CheckStatus

ADR_016_IDS = [
    "price_liquidity",
    "prior_impulse",
    "base_window",
    "resistance",
    "rising_lows",
    "price_position",
    "outperformance",
    "rs_line",
    "correction_resilience",
]
ADR_016_NAMES = [
    "Price and liquidity",
    "Prior impulse",
    "Base window",
    "Resistance",
    "Rising lows",
    "Price position",
    "Outperformance",
    "Relative strength line",
    "Correction resilience",
]
WINDOW_DEPENDENT = [
    C.PRIOR_IMPULSE,
    C.RESISTANCE,
    C.RISING_LOWS,
    C.PRICE_POSITION,
    C.RS_LINE,
]


# --- builders -----------------------------------------------------------------


def daily(closes, volumes):
    idx = pd.bdate_range("2026-01-01", periods=len(closes))
    close = pd.DataFrame({"A": np.array(closes, dtype=object)}, index=idx)
    volume = pd.DataFrame({"A": np.array(volumes, dtype=object)}, index=idx)
    return close, volume


def windows(valid=(True, True), eligible=(True, True), depth=(0.10, 0.20)):
    """Two lengths (13, 14) for one ticker; depth NaN where invalid."""
    v = np.array([valid])
    d = np.where(v, np.array([depth], dtype=float), np.nan)
    return BaseWindows(
        lengths=np.array([13, 14]),
        start_idx=np.where(v, np.array([[7, 6]]), UNAVAILABLE),
        highest_high=np.where(v, 100.0, np.nan),
        lowest_low=np.where(v, 100.0 * (1 - d), np.nan),
        depth=d,
        valid=v,
        eligible=np.array([eligible]),
    )


def best(column=0):
    chosen = column != UNAVAILABLE
    return BestWindow(
        duration_weeks=np.array([13 + column if chosen else UNAVAILABLE]),
        column_idx=np.array([column]),
        score=np.array([1.0 if chosen else np.nan]),
        n_candidates=np.array([1 if chosen else 0]),
    )


def impulse(qualified=True):
    return PriorImpulse(
        qualified=np.array([qualified]),
        start_idx=np.array([0 if qualified else -1]),
        end_idx=np.array([19 if qualified else -1]),
        length=np.array([20 if qualified else -1]),
        n_swing_highs=np.array([3 if qualified else 0]),
        n_swing_lows=np.array([2 if qualified else 0]),
        first_swing_high=np.array([50.0 if qualified else np.nan]),
        last_swing_high=np.array([80.0 if qualified else np.nan]),
        first_swing_low=np.array([45.0 if qualified else np.nan]),
        last_swing_low=np.array([70.0 if qualified else np.nan]),
        base_start=np.array([20]),
    )


def lows(passed=True, share=0.75):
    return RisingLows(
        passed=passed,
        n_lows=5,
        n_changes=4,
        n_positive=round(share * 4),
        n_tolerated=4 - round(share * 4),
        n_negative=0,
        positive_share=share,
        slope=0.24,
        slope_atr=0.12,
        enough_lows=True,
        share_ok=share >= 0.6,
        slope_ok=True,
    )


def out_bench(name, status="ok", margins=(0.05, 0.08), mandatory=True):
    horizons = (126, 252)
    if status != "ok":
        none = {n: None for n in horizons}
        return BenchmarkComparison(
            name, status, mandatory, none, none, {n: False for n in horizons}
        )
    m = dict(zip(horizons, margins))
    return BenchmarkComparison(
        name,
        status,
        mandatory,
        {n: 0.1 for n in horizons},
        m,
        {n: m[n] > 0 for n in horizons},
    )


def outperformance(spy=None, sector=None, industry=None, passed=True):
    benches = {
        "spy": spy or out_bench("spy"),
        "sector": sector or out_bench("sector"),
        "industry": industry or out_bench("industry", mandatory=False),
    }
    return OutperformanceResult(
        horizons=(126, 252),
        stock_valid=True,
        stock_returns={126: 0.15, 252: 0.18},
        benchmarks=benches,
        passed_by_horizon={126: passed, 252: passed},
        passed=passed,
    )


def rs_bench(name, status="ok", passed=True, mandatory=True):
    if status != "ok":
        return RsLineComparison(
            name, status, mandatory, None, None, False, False, False, False
        )
    distance = 0.04 if passed else 0.15
    return RsLineComparison(
        name, "ok", mandatory, distance, 0.001, passed, True, passed, passed
    )


def rs_line(spy=None, sector=None, industry=None, passed=True):
    benches = {
        "spy": spy or rs_bench("spy"),
        "sector": sector or rs_bench("sector"),
        "industry": industry or rs_bench("industry", mandatory=False),
    }
    return RsLineResult(stock_valid=True, benchmarks=benches, passed=passed)


def corr_bench(name, status="tested", passed=True, mandatory=True):
    corrections = ()
    if status == "tested":
        # stock dd 6% vs benchmark 10%: 6% <= 0.8 x 10% passes; 9% fails.
        stock_dd = 0.06 if passed else 0.09
        corrections = (CorrectionResult(10, 14, "tested", 0.10, stock_dd, passed),)
    return BenchmarkCorrectionResult(
        name, status, mandatory, corrections, passed and status != "invalid"
    )


def corrections(spy=None, sector=None, industry=None, testable=True, passed=True):
    benches = {
        "spy": spy or corr_bench("spy"),
        "sector": sector or corr_bench("sector"),
        "industry": industry
        or corr_bench("industry", status="not_testable", mandatory=False),
    }
    return CorrectionsResult(benchmarks=benches, testable=testable, passed=passed)


def passing_inputs(**changes):
    # 20 daily rows, close $50 x 1M shares = $50M average dollar volume.
    close, volume = daily([50.0] * 20, [1_000_000.0] * 20)
    base = MandatoryInputs(
        daily_close=close,
        daily_volume=volume,
        base_windows=windows(),
        best_window=best(0),
        prior_impulse=impulse(),
        weekly_atr=2.0,
        resistance=Resistance(level=100.0, touches=3, meets_minimum=True),
        rising_lows=lows(),
        price_position=PricePositionResult("ok", 0.86, True, 0.048, True, False),
        outperformance=outperformance(),
        rs_line=rs_line(),
        corrections=corrections(),
    )
    return replace(base, **changes)


def statuses(result):
    return {c.id: c.status for c in result.checks}


def check(result, check_id):
    return next(c for c in result.checks if c.id == check_id)


# --- enums --------------------------------------------------------------------


def test_check_status_values_are_exactly_the_four_adr_016_statuses():
    assert [s.value for s in CheckStatus] == [
        "passed",
        "failed",
        "unknown",
        "not_applicable",
    ]


def test_mandatory_check_id_values_are_the_nine_adr_016_ids_in_order():
    assert [c.value for c in MandatoryCheckId] == ADR_016_IDS


# --- passing stock ------------------------------------------------------------


def test_fully_passing_stock_has_nine_passed_checks():
    result = evaluate_mandatory_checks(passing_inputs())
    assert [c.status for c in result.checks] == [S.PASSED] * 9
    assert result.mandatory_passed is True
    assert result.failed_check_ids == ()


def test_passing_stock_with_no_testable_correction_is_not_applicable_and_passes():
    # SPY and sector usable but no correction tested -> no penalty (ADR-012).
    no_corr = corrections(
        spy=corr_bench("spy", status="not_testable"),
        sector=corr_bench("sector", status="not_testable"),
        testable=False,
    )
    result = evaluate_mandatory_checks(passing_inputs(corrections=no_corr))
    assert [c.status for c in result.checks] == [S.PASSED] * 8 + [S.NOT_APPLICABLE]
    assert result.mandatory_passed is True
    assert result.failed_check_ids == ()


def test_checks_carry_adr_016_ids_and_names_in_order():
    result = evaluate_mandatory_checks(passing_inputs())
    assert [c.id for c in result.checks] == ADR_016_IDS
    assert [c.name for c in result.checks] == ADR_016_NAMES


def test_result_is_immutable():
    result = evaluate_mandatory_checks(passing_inputs())
    assert isinstance(result.checks, tuple)
    with pytest.raises(AttributeError):
        result.mandatory_passed = False  # type: ignore[misc]
    with pytest.raises(AttributeError):
        result.checks[0].status = S.FAILED  # type: ignore[misc]


# --- one check failed ---------------------------------------------------------

FAILED_CASES = {
    # last close $4 <= $5 minimum
    C.PRICE_LIQUIDITY: dict(
        zip(("daily_close", "daily_volume"), daily([4.0] * 20, [5e6] * 20))
    ),
    C.PRIOR_IMPULSE: {"prior_impulse": impulse(qualified=False)},
    C.RESISTANCE: {"resistance": Resistance(level=None, touches=1)},
    C.RISING_LOWS: {"rising_lows": lows(passed=False, share=0.5)},
    C.PRICE_POSITION: {
        "price_position": PricePositionResult("ok", 0.5, False, None, False, False)
    },
    C.OUTPERFORMANCE: {
        "outperformance": outperformance(
            spy=out_bench("spy", margins=(0.05, -0.02)), passed=False
        )
    },
    C.RS_LINE: {"rs_line": rs_line(spy=rs_bench("spy", passed=False), passed=False)},
    C.CORRECTION_RESILIENCE: {
        "corrections": corrections(spy=corr_bench("spy", passed=False), passed=False)
    },
}


@pytest.mark.parametrize("check_id", list(FAILED_CASES), ids=str)
def test_only_one_check_failing_fails_that_check_alone(check_id):
    result = evaluate_mandatory_checks(passing_inputs(**FAILED_CASES[check_id]))
    expected = {c: S.PASSED for c in C} | {check_id: S.FAILED}
    assert statuses(result) == expected
    assert result.mandatory_passed is False
    assert result.failed_check_ids == (check_id,)


# --- one input unknown --------------------------------------------------------

UNKNOWN_CASES = {
    C.PRICE_LIQUIDITY: {"daily_close": None},
    C.PRIOR_IMPULSE: {"prior_impulse": None},
    C.RESISTANCE: {"resistance": None},
    C.RISING_LOWS: {"rising_lows": None},
    C.PRICE_POSITION: {
        "price_position": PricePositionResult(
            "invalid", None, False, None, False, False
        )
    },
    C.OUTPERFORMANCE: {"outperformance": None},
    C.RS_LINE: {"rs_line": None},
    C.CORRECTION_RESILIENCE: {"corrections": None},
}


@pytest.mark.parametrize("check_id", list(UNKNOWN_CASES), ids=str)
def test_only_one_input_missing_makes_that_check_unknown(check_id):
    result = evaluate_mandatory_checks(passing_inputs(**UNKNOWN_CASES[check_id]))
    expected = {c: S.PASSED for c in C} | {check_id: S.UNKNOWN}
    assert statuses(result) == expected
    assert result.mandatory_passed is False
    assert result.failed_check_ids == (check_id,)


@pytest.mark.parametrize("atr", [None, float("nan"), float("inf"), 0.0, -1.0])
def test_invalid_weekly_atr_makes_resistance_and_rising_lows_unknown(atr):
    # ATR is shared by checks 4 and 5, so both turn unknown, nothing else.
    result = evaluate_mandatory_checks(passing_inputs(weekly_atr=atr))
    expected = {c: S.PASSED for c in C} | {
        C.RESISTANCE: S.UNKNOWN,
        C.RISING_LOWS: S.UNKNOWN,
    }
    assert statuses(result) == expected
    assert result.failed_check_ids == (C.RESISTANCE, C.RISING_LOWS)
    assert "ATR" in check(result, C.RESISTANCE).reason


# --- base window --------------------------------------------------------------


def test_no_chosen_window_with_valid_windows_fails_base_and_unknowns_dependents():
    # Both windows valid but deeper than 25%: nothing eligible, nothing chosen.
    inputs = passing_inputs(
        base_windows=windows(eligible=(False, False), depth=(0.30, 0.40)),
        best_window=best(UNAVAILABLE),
    )
    result = evaluate_mandatory_checks(inputs)
    assert [c.id for c in result.checks] == ADR_016_IDS
    expected = (
        {c: S.PASSED for c in C}
        | {C.BASE_WINDOW: S.FAILED}
        | {c: S.UNKNOWN for c in WINDOW_DEPENDENT}
    )
    assert statuses(result) == expected
    assert result.failed_check_ids == (
        C.PRIOR_IMPULSE,
        C.BASE_WINDOW,
        C.RESISTANCE,
        C.RISING_LOWS,
        C.PRICE_POSITION,
        C.RS_LINE,
    )
    for c in WINDOW_DEPENDENT:
        assert "base window" in check(result, c).reason
    # shallowest valid depth 30.0% against the 25% maximum
    assert "30.0%" in check(result, C.BASE_WINDOW).reason
    assert "25%" in check(result, C.BASE_WINDOW).reason


def test_no_valid_window_makes_base_window_unknown():
    # Fewer than 13 weeks of history: no window is valid.
    inputs = passing_inputs(
        base_windows=windows(valid=(False, False), eligible=(False, False)),
        best_window=best(UNAVAILABLE),
    )
    result = evaluate_mandatory_checks(inputs)
    assert check(result, C.BASE_WINDOW).status is S.UNKNOWN
    assert all(check(result, c).status is S.UNKNOWN for c in WINDOW_DEPENDENT)


@pytest.mark.parametrize("field", ["base_windows", "best_window"])
def test_missing_base_window_input_makes_base_window_unknown(field):
    result = evaluate_mandatory_checks(passing_inputs(**{field: None}))
    assert check(result, C.BASE_WINDOW).status is S.UNKNOWN
    assert all(check(result, c).status is S.UNKNOWN for c in WINDOW_DEPENDENT)
    assert result.mandatory_passed is False


def test_chosen_window_reason_states_length_and_depth():
    # Column 1 is the 14-week window with depth 0.20.
    result = evaluate_mandatory_checks(passing_inputs(best_window=best(1)))
    reason = check(result, C.BASE_WINDOW).reason
    assert reason == "14-week base, depth 20.0% (needs 13-52 weeks, depth <= 25%)"


# --- all None -----------------------------------------------------------------


def test_all_none_input_gives_nine_unknown_checks():
    result = evaluate_mandatory_checks(MandatoryInputs())
    assert [c.id for c in result.checks] == ADR_016_IDS
    assert [c.status for c in result.checks] == [S.UNKNOWN] * 9
    assert result.mandatory_passed is False
    assert result.failed_check_ids == tuple(C)
    assert all(c.reason for c in result.checks)


# --- check 1 boundaries -------------------------------------------------------


def test_close_exactly_five_dollars_fails():
    # $5 x 3M shares = $15M liquidity, but the rule is close > $5.
    close, volume = daily([5.0] * 20, [3_000_000.0] * 20)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    item = check(result, C.PRICE_LIQUIDITY)
    assert item.status is S.FAILED
    assert item.reason == "close $5.00 (needs > $5.00)"


def test_average_dollar_volume_exactly_ten_million_passes():
    # $10 x 1M shares on each of 20 days = $10.0M average, threshold inclusive.
    close, volume = daily([10.0] * 20, [1_000_000.0] * 20)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    item = check(result, C.PRICE_LIQUIDITY)
    assert item.status is S.PASSED
    assert item.reason == (
        "close $10.00 (needs > $5.00), 20-day average dollar volume $10.0M "
        "(needs >= $10.0M)"
    )


def test_average_dollar_volume_below_ten_million_fails():
    # $10 x 999,999 shares = $9,999,990 < $10M.
    close, volume = daily([10.0] * 20, [999_999.0] * 20)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    assert check(result, C.PRICE_LIQUIDITY).status is S.FAILED


def test_fewer_than_twenty_rows_is_unknown():
    close, volume = daily([50.0] * 19, [1_000_000.0] * 19)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    item = check(result, C.PRICE_LIQUIDITY)
    assert item.status is S.UNKNOWN
    assert "20 valid daily bars" in item.reason


def test_invalid_bar_in_liquidity_window_is_unknown():
    close, volume = daily([50.0] * 20, [1_000_000.0] * 10 + [np.nan] + [1e6] * 9)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    assert check(result, C.PRICE_LIQUIDITY).status is S.UNKNOWN


def test_low_close_with_too_few_rows_is_failed_not_unknown():
    # Close $3 already fails; missing liquidity history cannot rescue it.
    close, volume = daily([3.0] * 5, [1_000_000.0] * 5)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    assert check(result, C.PRICE_LIQUIDITY).status is S.FAILED


@pytest.mark.parametrize("last", [np.nan, np.inf, 0.0, -1.0, "abc", True], ids=repr)
def test_invalid_decision_date_close_is_unknown(last):
    close, volume = daily([50.0] * 19 + [last], [1_000_000.0] * 20)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    item = check(result, C.PRICE_LIQUIDITY)
    assert item.status is S.UNKNOWN
    assert "decision-date close" in item.reason


def test_empty_close_frame_is_unknown():
    close, volume = daily([], [])
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    assert check(result, C.PRICE_LIQUIDITY).status is S.UNKNOWN


def test_misaligned_close_and_volume_is_unknown():
    close, volume = daily([50.0] * 20, [1_000_000.0] * 20)
    volume.index = volume.index + pd.Timedelta(days=1)
    result = evaluate_mandatory_checks(
        passing_inputs(daily_close=close, daily_volume=volume)
    )
    assert check(result, C.PRICE_LIQUIDITY).status is S.UNKNOWN


# --- outperformance and RS line benchmarks ------------------------------------


def test_outperformance_industry_unavailable_with_spy_and_sector_passing_passes():
    result = evaluate_mandatory_checks(
        passing_inputs(
            outperformance=outperformance(
                industry=out_bench("industry", "unavailable", mandatory=False)
            )
        )
    )
    item = check(result, C.OUTPERFORMANCE)
    assert item.status is S.PASSED
    assert "industry ETF unavailable" in item.reason
    # SPY margins 6M +5.0%, 12M +8.0%
    assert "SPY 6M +5.0%, 12M +8.0%" in item.reason


def test_outperformance_industry_invalid_is_unknown():
    result = evaluate_mandatory_checks(
        passing_inputs(
            outperformance=outperformance(
                industry=out_bench("industry", "invalid", mandatory=False),
                passed=False,
            )
        )
    )
    assert check(result, C.OUTPERFORMANCE).status is S.UNKNOWN


def test_outperformance_spy_failing_with_sector_invalid_is_failed():
    result = evaluate_mandatory_checks(
        passing_inputs(
            outperformance=outperformance(
                spy=out_bench("spy", margins=(0.0, 0.03)),
                sector=out_bench("sector", "invalid"),
                passed=False,
            )
        )
    )
    item = check(result, C.OUTPERFORMANCE)
    assert item.status is S.FAILED
    assert "sector ETF invalid" in item.reason


@pytest.mark.parametrize("status", ["unavailable", "invalid"])
def test_outperformance_sector_not_ok_with_spy_passing_is_unknown(status):
    result = evaluate_mandatory_checks(
        passing_inputs(
            outperformance=outperformance(
                sector=out_bench("sector", status), passed=False
            )
        )
    )
    assert check(result, C.OUTPERFORMANCE).status is S.UNKNOWN


def test_outperformance_invalid_stock_is_unknown():
    invalid = replace(outperformance(), stock_valid=False, passed=False)
    result = evaluate_mandatory_checks(passing_inputs(outperformance=invalid))
    item = check(result, C.OUTPERFORMANCE)
    assert item.status is S.UNKNOWN
    # 252-session horizon needs 253 closes.
    assert "253" in item.reason


def test_rs_line_industry_unavailable_with_spy_and_sector_passing_passes():
    result = evaluate_mandatory_checks(
        passing_inputs(
            rs_line=rs_line(
                industry=rs_bench("industry", "unavailable", mandatory=False)
            )
        )
    )
    item = check(result, C.RS_LINE)
    assert item.status is S.PASSED
    assert "SPY distance 4.0%, slope +0.0010/week" in item.reason
    assert "needs distance <= 10%, slope >= 0 vs" in item.reason


def test_rs_line_industry_invalid_is_unknown():
    result = evaluate_mandatory_checks(
        passing_inputs(
            rs_line=rs_line(
                industry=rs_bench("industry", "invalid", mandatory=False),
                passed=False,
            )
        )
    )
    assert check(result, C.RS_LINE).status is S.UNKNOWN


def test_rs_line_spy_failing_with_sector_invalid_is_failed():
    result = evaluate_mandatory_checks(
        passing_inputs(
            rs_line=rs_line(
                spy=rs_bench("spy", passed=False),
                sector=rs_bench("sector", "invalid"),
                passed=False,
            )
        )
    )
    assert check(result, C.RS_LINE).status is S.FAILED


def test_rs_line_invalid_stock_is_unknown():
    invalid = replace(rs_line(), stock_valid=False, passed=False)
    result = evaluate_mandatory_checks(passing_inputs(rs_line=invalid))
    assert check(result, C.RS_LINE).status is S.UNKNOWN


# --- correction resilience ----------------------------------------------------


def test_correction_tested_and_passed_is_passed():
    result = evaluate_mandatory_checks(passing_inputs())
    item = check(result, C.CORRECTION_RESILIENCE)
    assert item.status is S.PASSED
    # stock drawdown 6.0% vs benchmark 10.0%, threshold 0.8 x
    assert "SPY stock drawdown 6.0% vs 10.0%" in item.reason
    assert "0.8 x" in item.reason


def test_one_tested_correction_failed_is_failed():
    result = evaluate_mandatory_checks(
        passing_inputs(
            corrections=corrections(
                sector=corr_bench("sector", passed=False), passed=False
            )
        )
    )
    item = check(result, C.CORRECTION_RESILIENCE)
    assert item.status is S.FAILED
    assert "sector ETF stock drawdown 9.0% vs 10.0%" in item.reason


def test_no_correction_with_spy_and_sector_usable_is_not_applicable():
    no_corr = corrections(
        spy=corr_bench("spy", status="not_testable"),
        sector=corr_bench("sector", status="not_testable"),
        testable=False,
    )
    result = evaluate_mandatory_checks(passing_inputs(corrections=no_corr))
    item = check(result, C.CORRECTION_RESILIENCE)
    assert item.status is S.NOT_APPLICABLE
    assert "no correction was testable" in item.reason
    assert "no penalty" in item.reason
    assert C.CORRECTION_RESILIENCE not in result.failed_check_ids
    assert result.mandatory_passed is True


@pytest.mark.parametrize("status", ["unavailable", "invalid"])
def test_no_correction_with_sector_not_usable_is_unknown(status):
    no_corr = corrections(
        spy=corr_bench("spy", status="not_testable"),
        sector=corr_bench("sector", status=status, passed=False),
        testable=False,
        passed=False,
    )
    result = evaluate_mandatory_checks(passing_inputs(corrections=no_corr))
    item = check(result, C.CORRECTION_RESILIENCE)
    assert item.status is S.UNKNOWN
    assert f"sector ETF {status}" in item.reason
    assert result.failed_check_ids == (C.CORRECTION_RESILIENCE,)


def test_tested_correction_with_industry_invalid_is_unknown():
    result = evaluate_mandatory_checks(
        passing_inputs(
            corrections=corrections(
                industry=corr_bench(
                    "industry", status="invalid", passed=False, mandatory=False
                ),
                passed=False,
            )
        )
    )
    assert check(result, C.CORRECTION_RESILIENCE).status is S.UNKNOWN


def test_industry_unavailable_does_not_block_correction_pass():
    result = evaluate_mandatory_checks(
        passing_inputs(
            corrections=corrections(
                industry=corr_bench(
                    "industry", status="unavailable", passed=False, mandatory=False
                )
            )
        )
    )
    assert check(result, C.CORRECTION_RESILIENCE).status is S.PASSED


# --- reasons ------------------------------------------------------------------


def test_rising_lows_reason_states_values_and_thresholds():
    result = evaluate_mandatory_checks(
        passing_inputs(rising_lows=lows(passed=False, share=0.5))
    )
    assert check(result, C.RISING_LOWS).reason == (
        "5 swing lows (needs >= 3), 50% rising (needs >= 60%), "
        "slope +0.12 ATR/week (needs > 0)"
    )


def test_resistance_reason_states_touches_and_minimum():
    result = evaluate_mandatory_checks(passing_inputs())
    assert check(result, C.RESISTANCE).reason == "3 touches at 100.00 (needs >= 2)"


def test_price_position_reason_states_position_and_limit():
    result = evaluate_mandatory_checks(passing_inputs())
    assert check(result, C.PRICE_POSITION).reason == (
        "position 0.86 of the base range (needs >= 0.75)"
    )


def test_prior_impulse_reason_has_no_minimum_gain():
    # ADR-004: rising swings and trend, no percentage gain threshold.
    for qualified in (True, False):
        result = evaluate_mandatory_checks(
            passing_inputs(prior_impulse=impulse(qualified))
        )
        reason = check(result, C.PRIOR_IMPULSE).reason
        assert "30%" not in reason and "gain" not in reason
        assert "rising 30-week MA" in reason


def test_reasons_follow_library_constants(monkeypatch):
    # Thresholds are formatted from constants, never typed as literals.
    monkeypatch.setattr(mandatory_module, "MIN_TOUCHES", 7)
    monkeypatch.setattr(mandatory_module, "POSITION_LIMIT", 0.8)
    monkeypatch.setattr(mandatory_module, "DEFAULT_MIN_PRICE", 4.0)
    result = evaluate_mandatory_checks(passing_inputs())
    assert "(needs >= 7)" in check(result, C.RESISTANCE).reason
    assert "(needs >= 0.80)" in check(result, C.PRICE_POSITION).reason
    assert "(needs > $4.00)" in check(result, C.PRICE_LIQUIDITY).reason


@pytest.mark.parametrize(
    "inputs",
    [
        passing_inputs(),
        MandatoryInputs(),
        passing_inputs(**FAILED_CASES[C.RS_LINE]),
        passing_inputs(best_window=best(UNAVAILABLE)),
    ],
    ids=["passing", "all_none", "rs_failed", "no_window"],
)
def test_every_reason_is_a_non_empty_string(inputs):
    result = evaluate_mandatory_checks(inputs)
    assert all(isinstance(c.reason, str) and c.reason for c in result.checks)


# --- order --------------------------------------------------------------------


@pytest.mark.parametrize(
    "inputs",
    [
        passing_inputs(),
        MandatoryInputs(),
        passing_inputs(**FAILED_CASES[C.OUTPERFORMANCE]),
        passing_inputs(best_window=best(UNAVAILABLE)),
        passing_inputs(corrections=None, daily_close=None),
    ],
    ids=["passing", "all_none", "outperf_failed", "no_window", "two_unknown"],
)
def test_check_ids_always_follow_adr_016_order(inputs):
    result = evaluate_mandatory_checks(inputs)
    assert [c.id for c in result.checks] == ADR_016_IDS
    assert len(result.checks) == 9


def test_failed_check_ids_follow_check_order():
    result = evaluate_mandatory_checks(
        passing_inputs(corrections=None, daily_close=None, rs_line=None)
    )
    assert result.failed_check_ids == (
        C.PRICE_LIQUIDITY,
        C.RS_LINE,
        C.CORRECTION_RESILIENCE,
    )
