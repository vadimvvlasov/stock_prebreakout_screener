"""Tests for the rising swing lows check (ADR-006).

Prices are small hand-made lists (synthetic, no market data). Tolerance is
0.25 ATR, inclusive; share threshold 0.60 with no epsilon; slope is the
least-squares slope of price / ATR on the week index, positive when > 0.
"""

import math

import numpy as np
import pytest

from screener.features.rising_lows import (
    NEGATIVE,
    POSITIVE,
    TOLERATED,
    AtrToleranceRule,
    check_rising_lows,
)


def _check(prices, atr=1.0, weeks=None):
    if weeks is None:
        weeks = list(range(len(prices)))
    return check_rising_lows(np.array(prices, dtype=float), np.array(weeks), atr)


def test_clean_uptrend_passes():
    # 10, 11, 12, 13: 3 changes, all +1 (positive); slope exactly 1 price per
    # week = 1 ATR per week.
    r = _check([10, 11, 12, 13])
    assert r.passed and r.enough_lows and r.share_ok and r.slope_ok
    assert (r.n_lows, r.n_changes, r.n_positive) == (4, 3, 3)
    assert r.positive_share == 1.0
    assert r.slope == pytest.approx(1.0)
    assert r.slope_atr == pytest.approx(1.0)


def test_slope_is_reported_in_atr_units():
    # +2 price per week with ATR 4 is 0.5 ATR per week.
    r = _check([10, 12, 14, 16], atr=4.0)
    assert r.slope == pytest.approx(2.0)
    assert r.slope_atr == pytest.approx(0.5)


def test_share_exactly_sixty_percent_passes():
    # 10, 11, 12, 13, 12.5, 12: changes +1 +1 +1 -0.5 -0.5; the -0.5 drops
    # exceed 0.25 ATR so they are negative. 3 of 5 = 0.6, slope still > 0.
    r = _check([10, 11, 12, 13, 12.5, 12])
    assert (r.n_changes, r.n_positive, r.n_negative) == (5, 3, 2)
    assert r.positive_share == 0.6
    assert r.share_ok and r.slope_ok and r.passed


def test_share_fifty_percent_fails():
    # 10, 11, 12, 13, 12.5, 12, 11.5: 3 positive of 6 changes = 0.5.
    r = _check([10, 11, 12, 13, 12.5, 12, 11.5])
    assert (r.n_changes, r.n_positive) == (6, 3)
    assert r.positive_share == 0.5
    assert not r.share_ok and not r.passed


def test_share_forty_percent_fails():
    # 10, 11, 12, 11, 10, 9.5? changes +1 +1 -1 -1 -0.5 -> 2 of 5 = 0.4
    r = _check([10, 11, 12, 11, 10, 9.5])
    assert (r.n_changes, r.n_positive) == (5, 2)
    assert r.positive_share == 0.4
    assert not r.share_ok and not r.passed


def test_falling_lows_fail_with_negative_slope_and_zero_share():
    r = _check([13, 12, 11, 10])
    assert not r.passed
    assert r.positive_share == 0.0
    assert r.slope == pytest.approx(-1.0)
    assert not r.slope_ok


def test_high_share_with_non_positive_slope_fails_on_slope_only():
    # 10..15 then 1: 5 of 6 changes positive (0.833). Slope on x=0..6:
    # sum((x-3)*y) = -30-22-12+0+14+30+3 = -17, sxx = 28 -> -17/28 < 0.
    r = _check([10, 11, 12, 13, 14, 15, 1])
    assert r.share_ok and not r.slope_ok and not r.passed
    assert r.slope == pytest.approx(-17 / 28)


def test_equal_lows_have_zero_slope_zero_share_and_fail():
    # 0.1 is not exactly representable; the slope must still be exactly 0.
    r = _check([0.1, 0.1, 0.1, 0.1], atr=0.1)
    assert r.slope == 0.0
    assert r.positive_share == 0.0
    assert (r.n_tolerated, r.n_positive, r.n_negative) == (3, 0, 0)
    assert not r.passed


def test_drop_exactly_at_tolerance_is_tolerated_and_neutral():
    # ATR 1, tol 0.25: 12 -> 11.75 is -0.25, tolerated. Changes +1 +1 -0.25 +1:
    # 3 positive of 4 = 0.75, so the tolerated change is in the denominator.
    r = _check([10, 11, 12, 11.75, 12.75])
    assert (r.n_changes, r.n_positive, r.n_tolerated, r.n_negative) == (4, 3, 1, 0)
    assert r.positive_share == 0.75
    assert r.passed


def test_drop_just_beyond_tolerance_is_negative():
    # 12 -> 11.74 is -0.26, beyond 0.25 ATR: negative.
    r = _check([10, 11, 12, 11.74, 12.75])
    assert (r.n_positive, r.n_tolerated, r.n_negative) == (3, 0, 1)
    assert r.positive_share == 0.75


def test_tolerance_scales_with_atr():
    # ATR 4: tol 1.0. 20 -> 19 is exactly -1.0 tolerated; 20 -> 18.9 negative.
    assert _check([16, 20, 19], atr=4.0).n_tolerated == 1
    assert _check([16, 20, 18.9], atr=4.0).n_negative == 1


def test_three_lows_pass_only_with_both_changes_positive():
    assert _check([10, 11, 12]).passed
    one = _check([10, 11, 10.5])  # share 0.5
    assert one.positive_share == 0.5 and not one.passed
    zero = _check([12, 11, 10])
    assert zero.positive_share == 0.0 and not zero.passed


@pytest.mark.parametrize("prices", [[], [10.0], [10.0, 11.0]])
def test_fewer_than_three_lows_do_not_pass_and_invent_nothing(prices):
    r = _check(prices)
    assert not r.enough_lows and not r.passed
    assert r.positive_share is None and r.slope is None and r.slope_atr is None
    assert r.n_lows == len(prices)


@pytest.mark.parametrize("atr", [None, math.nan, math.inf, -math.inf, 0.0, -1.0])
def test_invalid_atr_never_passes(atr):
    r = _check([10, 11, 12, 13], atr=atr)
    assert not r.passed and r.positive_share is None and r.slope is None


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 0.0, -5.0])
def test_invalid_price_never_passes(bad):
    r = _check([10, 11, bad, 13])
    assert not r.passed and r.positive_share is None


@pytest.mark.parametrize(
    "weeks",
    [[0, 1, 1, 2], [0, 2, 1, 3], [3, 2, 1, 0]],
    ids=["duplicate", "unsorted", "descending"],
)
def test_bad_week_indices_never_pass(weeks):
    r = _check([10, 11, 12, 13], weeks=weeks)
    assert not r.passed and r.slope is None


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        _check([10, 11, 12], weeks=[0, 1])


def test_non_1d_input_raises():
    with pytest.raises(ValueError):
        check_rising_lows(np.ones((2, 2)), np.array([0, 1]), 1.0)


def test_week_gaps_weight_the_slope():
    # x = 0, 1, 10; y = 10, 11, 12. mean x = 11/3, mean y = 11.
    # sxy = sum((x-xm)*(y-ym)) = (-11/3)(-1) + (-8/3)(0) + (19/3)(1) = 10
    # sxx = (121 + 64 + 361)/9 = 546/9 -> slope = 10 * 9 / 546 = 90/546
    r = _check([10, 11, 12], weeks=[0, 1, 10])
    assert r.slope == pytest.approx(90 / 546)


def test_int_and_float_prices_give_same_result():
    ints = check_rising_lows(np.array([10, 11, 12, 13]), np.array([0, 1, 2, 3]), 1)
    floats = _check([10.0, 11.0, 12.0, 13.0])
    assert ints == floats


def test_inputs_are_not_mutated():
    prices = np.array([10.0, 11.0, 12.0, 13.0])
    weeks = np.array([0, 1, 2, 3])
    check_rising_lows(prices, weeks, 1.0)
    assert prices.tolist() == [10.0, 11.0, 12.0, 13.0]
    assert weeks.tolist() == [0, 1, 2, 3]


def test_same_prefix_gives_same_result_when_later_low_exists():
    # The caller passes only the prefix known at week t; a later low that
    # exists elsewhere does not change the answer for that prefix.
    full = np.array([10.0, 11.0, 12.0, 5.0])
    weeks = np.array([0, 1, 2, 3])
    before = check_rising_lows(full[:3].copy(), weeks[:3].copy(), 1.0)
    after = check_rising_lows(full[:3], weeks[:3], 1.0)
    assert before == after and before.passed


def test_result_is_frozen():
    r = _check([10, 11, 12])
    with pytest.raises(AttributeError):
        r.passed = False  # type: ignore[misc]


def test_default_rule_labels_changes():
    labels = AtrToleranceRule().classify(np.array([1.0, 0.0, -0.25, -0.26]), 1.0)
    assert labels.tolist() == [POSITIVE, TOLERATED, TOLERATED, NEGATIVE]


def test_custom_rule_is_used():
    class AllPositive:
        def classify(self, changes, atr):
            return np.full(changes.shape, POSITIVE, dtype=np.int64)

    r = check_rising_lows(
        np.array([12.0, 11.0, 10.0]), np.array([0, 1, 2]), 1.0, rule=AllPositive()
    )
    assert r.positive_share == 1.0 and r.share_ok
    assert not r.slope_ok and not r.passed


def test_tolerance_is_a_parameter_of_the_default_rule():
    labels = AtrToleranceRule(tolerance_atr=1.0).classify(np.array([-1.0, -1.1]), 1.0)
    assert labels.tolist() == [TOLERATED, NEGATIVE]
