"""No-look-ahead tests of swing points, ATR and resistance (task #53).

Synthetic data (synthetic=True): seeded random walks, hand-made arrays.
Every test runs the shared harness ``tests/lookahead.py``.
"""

import numpy as np
import pytest

from screener.features.atr import atr
from screener.features.resistance import find_resistance
from screener.features.swing_points import KIND_HIGH, detect_swing_points
from tests.lookahead import (
    assert_no_lookahead,
    assert_randomization_invariant,
    assert_truncation_invariant,
    ohlc_scramble,
    truncate_columns,
)

SYNTHETIC = True
N = 80
PERIOD = 14


def make_ohlc():
    """(high, low, close) of 2 tickers, high >= close >= low > 0, 80 weeks."""
    rng = np.random.default_rng(53)
    close = 100 + np.cumsum(rng.normal(size=(2, N)), axis=1)
    high = close + rng.uniform(0.1, 1.0, size=close.shape)
    low = close - rng.uniform(0.1, 1.0, size=close.shape)
    return [high, low, close]


OHLC = make_ohlc()
CHECK = {"truncate": truncate_columns, "scramble": ohlc_scramble}


def confirm_indices():
    points = detect_swing_points(OHLC[0], OHLC[1])
    return sorted({int(i) for i in points.confirm_idx})


# t: first index, before warm-up, around warm-up end, middle, last index.
T_VALUES = [0, 5, PERIOD - 1, 40, N - 1]


def _swing(arrays):
    return detect_swing_points(arrays[0], arrays[1])


def _swing_at(points, t):
    known = points.known_as_of(t)
    return (
        known.ticker,
        known.extreme_idx,
        known.confirm_idx,
        known.kind,
        known.price,
        known.n_weeks,
    )


@pytest.mark.parametrize("t", T_VALUES + confirm_indices()[:3])
def test_swing_points_known_as_of_t_ignore_later_data(t):
    assert_no_lookahead(_swing, OHLC, t, extract=_swing_at, **CHECK)


def test_swing_points_t_is_a_confirmation_week_with_a_point_known_exactly_then():
    # confirm_idx = extreme_idx + 2: the point appears in known_as_of(t) at t only.
    t = confirm_indices()[2]
    points = detect_swing_points(OHLC[0], OHLC[1])
    assert (points.known_as_of(t).confirm_idx == t).any()
    assert not (points.known_as_of(t - 1).confirm_idx == t).any()
    assert_no_lookahead(_swing, OHLC, t, extract=_swing_at, **CHECK)


def _atr(arrays):
    return atr(*arrays, period=PERIOD)


@pytest.mark.parametrize("t", T_VALUES)
def test_atr_and_atr_pct_at_t_ignore_later_data(t):
    assert_no_lookahead(
        _atr, OHLC, t, extract=lambda out, t: (out[0][:, t], out[1][:, t]), **CHECK
    )


def test_atr_before_warm_up_is_all_nan_in_both_runs():
    # The first PERIOD - 1 columns have no ATR, so equal means NaN == NaN.
    values, pct = _atr(truncate_columns(OHLC, 5))
    assert np.isnan(values[:, 5]).all() and np.isnan(pct[:, 5]).all()


def _resistance_at(t):
    def compute(arrays):
        known = detect_swing_points(arrays[0], arrays[1]).known_as_of(t)
        highs = known.price[(known.ticker == 0) & (known.kind == KIND_HIGH)]
        return find_resistance(highs, float(_atr(arrays)[0][0, t]))

    return compute


def _resistance_fields(res, t):
    return (res.level, res.touches, res.indices.tolist(), res.is_plus)


@pytest.mark.parametrize("t", [PERIOD, 30, 40, 60, N - 1])
def test_resistance_from_swing_highs_known_at_t_ignores_later_data(t):
    assert_no_lookahead(_resistance_at(t), OHLC, t, extract=_resistance_fields, **CHECK)


def test_resistance_inputs_are_non_trivial_at_the_tested_t():
    # Guard against a vacuous test: some t finds a resistance level.
    levels = [_resistance_at(t)(OHLC).level for t in (30, 40, 60, N - 1)]
    assert any(level is not None for level in levels)


# --- the harness fails loudly -----------------------------------------------------


def _global_max(arrays):
    return arrays[0] + arrays[0].max()


def _next_value(arrays):
    return np.roll(arrays[0], -1, axis=-1)


@pytest.mark.parametrize("compute", [_global_max, _next_value])
def test_harness_truncation_check_raises_on_look_ahead_function(compute):
    with pytest.raises(AssertionError):
        assert_truncation_invariant(
            compute,
            OHLC,
            40,
            extract=lambda out, t: out[:, t],
            truncate=truncate_columns,
        )


@pytest.mark.parametrize("compute", [_global_max, _next_value])
def test_harness_randomization_check_raises_on_look_ahead_function(compute):
    with pytest.raises(AssertionError):
        assert_randomization_invariant(
            compute, OHLC, 40, extract=lambda out, t: out[:, t], scramble=ohlc_scramble
        )


def test_harness_passes_a_causal_function_at_the_last_index():
    assert_no_lookahead(
        lambda arrays: arrays[0] * 2.0,
        OHLC,
        N - 1,
        extract=lambda out, t: out[:, t],
        **CHECK,
    )
