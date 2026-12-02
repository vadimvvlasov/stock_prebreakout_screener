"""Tests for the pullback depth contraction feature (spec section 7.5).

Points are small hand-made lists (synthetic, no market data). Most tests use
swing highs of 100 so depths read directly as percentages of the price.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from screener.features.pullback_depth import (
    MIN_PULLBACKS,
    PullbackDepth,
    pullback_depth_contraction,
)
from screener.features.swing_points import KIND_HIGH, KIND_LOW, detect_swing_points


def _run(highs, lows):
    """``highs`` and ``lows`` are lists of (week, price)."""
    hw, hp = ([p[0] for p in highs], [p[1] for p in highs])
    lw, lp = ([p[0] for p in lows], [p[1] for p in lows])
    return pullback_depth_contraction(hp, hw, lp, lw)


def _three_highs(low_prices):
    """Highs of 100 at weeks 0, 10, 20; one low at weeks 5, 15, 25."""
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = list(zip((5, 15, 25), low_prices))
    return _run(highs, lows)


def test_min_pullbacks_constant_is_three():
    assert MIN_PULLBACKS == 3


def test_shrinking_depths_give_share_one():
    # Lows 80, 88, 94 under highs of 100: depths 0.20, 0.12, 0.06.
    # Pairs: 0.12 < 0.20, 0.06 < 0.12 -> 2 of 2 decreasing.
    r = _three_highs([80.0, 88.0, 94.0])
    assert r.status == "ok"
    assert r.depths == pytest.approx((0.20, 0.12, 0.06))
    assert (r.n_pullbacks, r.n_decreasing) == (3, 2)
    assert r.decreasing_share == 1.0


def test_growing_depths_give_share_zero():
    # Depths 0.06, 0.12, 0.20: no pair shrinks.
    r = _three_highs([94.0, 88.0, 80.0])
    assert r.status == "ok"
    assert (r.n_pullbacks, r.n_decreasing) == (3, 0)
    assert r.decreasing_share == 0.0


def test_mixed_depths_give_two_thirds():
    # Depths 0.10, 0.15, 0.08, 0.05. Pairs: 0.15 < 0.10 no, 0.08 < 0.15 yes,
    # 0.05 < 0.08 yes -> 2 of 3.
    highs = [(0, 100.0), (10, 100.0), (20, 100.0), (30, 100.0)]
    lows = [(5, 90.0), (15, 85.0), (25, 92.0), (35, 95.0)]
    r = _run(highs, lows)
    assert r.status == "ok"
    assert r.depths == pytest.approx((0.10, 0.15, 0.08, 0.05))
    assert (r.n_pullbacks, r.n_decreasing) == (4, 2)
    assert r.decreasing_share == 2 / 3


def test_equal_depths_are_not_decreasing_but_stay_in_denominator():
    # Depths 0.10 three times: 0 of 2 pairs strictly shrink.
    r = _three_highs([90.0, 90.0, 90.0])
    assert r.status == "ok"
    assert (r.n_pullbacks, r.n_decreasing) == (3, 0)
    assert r.decreasing_share == 0.0


def test_two_lows_between_same_highs_use_only_the_lowest():
    # Between highs at 0 and 10 the lows are 95 (week 3) and 80 (week 6):
    # lowest 80 gives depth 0.20, not 0.05. The others give 0.12 and 0.06.
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = [(3, 95.0), (6, 80.0), (15, 88.0), (25, 94.0)]
    r = _run(highs, lows)
    assert r.depths == pytest.approx((0.20, 0.12, 0.06))
    assert r.n_pullbacks == 3


def test_high_without_low_before_next_high_is_skipped():
    # Highs at 0 and 4 with no low between: the first has no pullback.
    # The remaining highs (4, 10, 20) give depths 0.20, 0.12, 0.06.
    highs = [(0, 100.0), (4, 100.0), (10, 100.0), (20, 100.0)]
    lows = [(5, 80.0), (15, 88.0), (25, 94.0)]
    r = _run(highs, lows)
    assert r.status == "ok"
    assert r.depths == pytest.approx((0.20, 0.12, 0.06))
    assert r.n_pullbacks == 3


def test_trailing_high_without_later_low_is_ignored():
    # Three complete pullbacks (0.20, 0.12, 0.06) and a high at week 30 with
    # no low after it.
    highs = [(0, 100.0), (10, 100.0), (20, 100.0), (30, 120.0)]
    lows = [(5, 80.0), (15, 88.0), (25, 94.0)]
    r = _run(highs, lows)
    assert r.n_pullbacks == 3
    assert r.depths == pytest.approx((0.20, 0.12, 0.06))


def test_low_before_first_high_is_not_used():
    # The low at week 1 precedes the high at week 5 and belongs to no high.
    highs = [(5, 100.0), (15, 100.0), (25, 100.0)]
    lows = [(1, 50.0), (10, 80.0), (20, 88.0), (30, 94.0)]
    r = _run(highs, lows)
    assert r.depths == pytest.approx((0.20, 0.12, 0.06))


def test_low_after_last_high_counts_even_if_far_away():
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = [(5, 80.0), (15, 88.0), (60, 94.0)]
    r = _run(highs, lows)
    assert r.n_pullbacks == 3


@pytest.mark.parametrize("low_price", [100.0, 105.0])
def test_low_not_below_its_high_gives_no_pullback(low_price):
    # The first high (100) has only a low at 100 or above: no pullback, so only
    # two pullbacks remain and the result is insufficient.
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = [(5, low_price), (15, 88.0), (25, 94.0)]
    r = _run(highs, lows)
    assert r.status == "insufficient"
    assert r.depths == pytest.approx((0.12, 0.06))
    assert r.n_pullbacks == 2


def test_exactly_three_pullbacks_is_enough():
    assert _three_highs([80.0, 88.0, 94.0]).status == "ok"


def test_two_pullbacks_are_insufficient():
    highs = [(0, 100.0), (10, 100.0)]
    lows = [(5, 80.0), (15, 88.0)]
    r = _run(highs, lows)
    assert r.status == "insufficient"
    assert r.decreasing_share is None
    assert r.n_pullbacks == 2
    assert r.depths == pytest.approx((0.20, 0.12))


@pytest.mark.parametrize(
    ("highs", "lows"),
    [
        ([], []),
        ([(0, 100.0)], []),
        ([], [(5, 80.0)]),
    ],
)
def test_empty_or_missing_side_is_insufficient_without_error(highs, lows):
    r = _run(highs, lows)
    assert r.status == "insufficient"
    assert r.decreasing_share is None
    assert r.n_pullbacks == 0


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf, 0.0, -5.0])
def test_bad_high_price_is_invalid(bad):
    highs = [(0, 100.0), (10, bad), (20, 100.0)]
    lows = [(5, 80.0), (15, 88.0), (25, 94.0)]
    r = _run(highs, lows)
    assert r.status == "invalid"
    assert r.decreasing_share is None


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf, 0.0, -5.0])
def test_bad_low_price_is_invalid(bad):
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = [(5, 80.0), (15, bad), (25, 94.0)]
    r = _run(highs, lows)
    assert r.status == "invalid"
    assert r.decreasing_share is None


@pytest.mark.parametrize("weeks", [[0, 10, 10], [10, 0, 20], [0, np.nan, 20]])
def test_high_weeks_not_strictly_increasing_are_invalid(weeks):
    highs = list(zip(weeks, (100.0, 100.0, 100.0)))
    lows = [(5, 80.0), (15, 88.0), (25, 94.0)]
    assert _run(highs, lows).status == "invalid"


@pytest.mark.parametrize("weeks", [[5, 15, 15], [15, 5, 25], [5, np.inf, 25]])
def test_low_weeks_not_strictly_increasing_are_invalid(weeks):
    highs = [(0, 100.0), (10, 100.0), (20, 100.0)]
    lows = list(zip(weeks, (80.0, 88.0, 94.0)))
    assert _run(highs, lows).status == "invalid"


def test_invalid_input_with_too_few_points_is_still_invalid():
    assert _run([(0, np.nan)], []).status == "invalid"


@pytest.mark.parametrize(
    "args",
    [
        ([100.0, 100.0], [0], [80.0], [5]),
        ([100.0], [0], [80.0, 88.0], [5]),
        ([[100.0]], [[0]], [80.0], [5]),
        ([100.0], [0], [[80.0]], [[5]]),
    ],
)
def test_malformed_shapes_raise_value_error(args):
    with pytest.raises(ValueError):
        pullback_depth_contraction(*args)


def test_result_is_frozen_and_has_no_pass_field():
    r = _three_highs([80.0, 88.0, 94.0])
    assert isinstance(r, PullbackDepth)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.status = "invalid"  # type: ignore[misc]
    names = {f.name for f in dataclasses.fields(PullbackDepth)}
    assert names == {
        "status",
        "depths",
        "n_pullbacks",
        "n_decreasing",
        "decreasing_share",
    }


def test_accepts_numpy_arrays():
    r = pullback_depth_contraction(
        np.array([100.0, 100.0, 100.0]),
        np.array([0, 10, 20]),
        np.array([80.0, 88.0, 94.0]),
        np.array([5, 15, 25]),
    )
    assert r.decreasing_share == 1.0


# --- integration with detect_swing_points / known_as_of -----------------------

N_WEEKS = 30
# Base weeks: high 99, low 95. Spikes: swing highs of 100 at weeks 2, 8, 14,
# 20 and swing lows at weeks 5, 11, 17, 23. Each spike is a strict extreme
# against its four neighbours. Low spikes give depths 0.20, 0.12, 0.06 for the
# first three highs; the low at week 23 (price 90, depth 0.10) is confirmed at
# week 25.
HIGH_WEEKS = (2, 8, 14, 20)
LOW_SPIKES = {5: 80.0, 11: 88.0, 17: 94.0, 23: 90.0}


def _weekly_series():
    high = np.full((1, N_WEEKS), 99.0)
    low = np.full((1, N_WEEKS), 95.0)
    for w in HIGH_WEEKS:
        high[0, w] = 100.0
    for w, price in LOW_SPIKES.items():
        low[0, w] = price
    return high, low


def _feature_as_of(points, t):
    known = points.known_as_of(t)
    highs = known.kind == KIND_HIGH
    lows = known.kind == KIND_LOW
    return pullback_depth_contraction(
        known.price[highs],
        known.extreme_idx[highs],
        known.price[lows],
        known.extreme_idx[lows],
    )


def test_swing_points_pipeline_gives_hand_computed_share():
    high, low = _weekly_series()
    # At t = 29 all four pullbacks are known: depths 0.20, 0.12, 0.06, 0.10.
    # Pairs: yes, yes, no (0.10 > 0.06) -> 2 of 3.
    r = _feature_as_of(detect_swing_points(high, low), 29)
    assert r.depths == pytest.approx((0.20, 0.12, 0.06, 0.10))
    assert r.decreasing_share == 2 / 3


def test_result_is_identical_after_later_weeks_are_appended():
    high, low = _weekly_series()
    t = 24
    truncated = detect_swing_points(high[:, : t + 1], low[:, : t + 1])
    full = detect_swing_points(high, low)
    assert _feature_as_of(full, t) == _feature_as_of(truncated, t)


def test_swing_low_confirmed_after_decision_week_does_not_change_result():
    high, low = _weekly_series()
    points = detect_swing_points(high, low)
    # Week 23's low is confirmed at week 25. At t = 24 it is unknown, so the
    # high at week 20 is a trailing high: 3 pullbacks, share 1.0. At t = 25 the
    # fourth pullback (0.10) appears and the share becomes 2/3.
    before = _feature_as_of(points, 24)
    after = _feature_as_of(points, 25)
    assert before.depths == pytest.approx((0.20, 0.12, 0.06))
    assert before.decreasing_share == 1.0
    assert after.decreasing_share == 2 / 3
