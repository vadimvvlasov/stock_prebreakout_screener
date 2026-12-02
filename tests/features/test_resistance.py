"""Tests for resistance clustering (ADR-005).

Prices are small hand-made lists (synthetic, no market data).
"""

import itertools

import numpy as np
import pytest

from screener.features.resistance import (
    SpanClusterRule,
    find_resistance,
)


def _res(prices, atr):
    return find_resistance(np.array(prices, dtype=float), atr)


def test_two_highs_exactly_one_atr_apart_are_clustered():
    r = _res([10.0, 12.0], 2.0)
    assert r.touches == 2
    assert r.level == 11.0
    assert r.meets_minimum and not r.is_plus


def test_two_highs_just_above_one_atr_are_not_clustered():
    r = _res([10.0, 12.0001], 2.0)
    assert r.level is None
    assert r.touches == 0
    assert not r.meets_minimum


def test_two_highs_just_below_one_atr_are_clustered():
    assert _res([10.0, 11.9999], 2.0).touches == 2


def test_float_rounding_at_boundary_still_clusters():
    # 10.3 - 10.1 is 0.2000000000000011 in floats; ATR is 0.2000000000000011.
    assert _res([10.1, 10.3], 10.3 - 10.1).touches == 2


def test_odd_count_level_is_the_middle_value():
    # Sorted 10, 10.5, 12 with ATR 2: median is 10.5 (mean would be 10.833).
    assert _res([12.0, 10.0, 10.5], 2.0).level == 10.5


def test_even_count_level_is_mean_of_two_middle_values():
    # Sorted 10, 10.5, 11, 13 with ATR 3: median = (10.5 + 11) / 2 = 10.75.
    r = _res([10.0, 10.5, 11.0, 13.0], 3.0)
    assert r.touches == 4
    assert r.level == 10.75


def test_three_touches_is_plus():
    r = _res([10.0, 10.5, 11.0], 1.0)
    assert r.touches == 3
    assert r.meets_minimum and r.is_plus


def test_outlier_does_not_join_or_shift_median():
    # Cluster 10, 10.2, 10.4 (median 10.2); 20 is far away.
    r = _res([10.0, 20.0, 10.2, 10.4], 1.0)
    assert r.touches == 3
    assert r.level == 10.2
    assert 1 not in r.indices.tolist()


# Chain A=10, B=11, C=12 with ATR 1.2 ... A-B and B-C within, A-C (2) not.
# Candidates {A,B} (median 10.5) and {B,C} (median 11.5): equal touches, the
# higher median wins, so the level is 11.5 (ADR-005 tie-break).
CHAIN = [10.0, 11.0, 12.0]


def test_chain_overlap_picks_higher_median_on_equal_touches():
    r = _res(CHAIN, 1.0)
    assert r.touches == 2
    assert r.level == 11.5


@pytest.mark.parametrize("perm", list(itertools.permutations(range(3))))
def test_chain_overlap_result_is_independent_of_input_order(perm):
    prices = np.array([CHAIN[i] for i in perm])
    r = find_resistance(prices, 1.0)
    assert r.level == 11.5
    assert r.touches == 2
    assert sorted(prices[r.indices].tolist()) == [11.0, 12.0]


def test_overlap_larger_cluster_beats_higher_median():
    # Candidates {10,10.5,11} (3 touches) and {11,11.9} (2): most touches wins.
    r = _res([10.0, 10.5, 11.0, 11.9], 1.0)
    assert r.touches == 3
    assert r.level == 10.5


def test_chain_is_not_merged_transitively():
    # 10-11 and 11-12 are within 1, 10-12 is not: never 3 touches.
    assert _res(CHAIN, 1.0).touches == 2


def test_duplicate_prices_cluster_together():
    r = _res([10.0, 10.0], 0.5)
    assert r.touches == 2
    assert r.level == 10.0


@pytest.mark.parametrize("prices", [[], [10.0]])
def test_fewer_than_two_highs_is_no_resistance(prices):
    r = _res(prices, 1.0)
    assert r.level is None
    assert r.touches == 0
    assert not r.meets_minimum and not r.is_plus


def test_no_cluster_with_two_touches_is_no_resistance():
    r = _res([10.0, 20.0, 30.0], 1.0)
    assert r.level is None
    assert not r.meets_minimum


@pytest.mark.parametrize("atr", [None, np.nan, 0.0, -1.0, np.inf])
def test_invalid_atr_is_not_passing(atr):
    r = _res([10.0, 10.1], atr)
    assert r.level is None
    assert not r.meets_minimum


@pytest.mark.parametrize("bad", [np.nan, 0.0, -5.0, np.inf])
def test_invalid_price_is_not_passing(bad):
    r = _res([10.0, 10.1, bad], 1.0)
    assert r.level is None
    assert not r.meets_minimum


def test_non_1d_prices_raise_value_error():
    with pytest.raises(ValueError):
        find_resistance(np.ones((2, 2)), 1.0)


def test_inputs_are_not_mutated():
    prices = np.array([12.0, 10.0, 11.0])
    find_resistance(prices, 1.0)
    assert prices.tolist() == [12.0, 10.0, 11.0]


def test_custom_rule_is_used():
    class PairsOnly:
        def candidates(self, prices, atr):
            return [np.array([0, 1])]

    r = find_resistance(np.array([10.0, 50.0, 10.1]), 1.0, rule=PairsOnly())
    assert r.touches == 2
    assert r.level == 30.0


def test_span_rule_returns_maximal_candidates_only():
    cands = SpanClusterRule().candidates(np.array([10.0, 10.5, 11.0, 20.0]), 1.0)
    assert [c.tolist() for c in cands] == [[0, 1, 2], [3]]
