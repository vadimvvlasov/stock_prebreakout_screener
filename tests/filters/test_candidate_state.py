"""Tests for the candidate state machine (task 46, spec section 13)."""

from datetime import date

import numpy as np
import pytest
from _support.synthetic_ohlcv import Flat, SeriesSpec, Trend, generate

from screener.domain.enums import CandidateState
from screener.features.base_windows import UNAVAILABLE
from screener.filters.candidate_state import CandidateStates, assign_candidate_states

NAN = np.nan
INF = np.inf
PRE = CandidateState.PRE_BREAKOUT
WATCH = CandidateState.BREAKOUT_WATCH
CONF = CandidateState.CONFIRMED_BREAKOUT


def _run(close, resistance=100.0, passed=True, confirmed=False):
    close = np.atleast_2d(np.asarray(close, dtype=float))
    shape = close.shape
    res = np.broadcast_to(np.asarray(resistance, dtype=float), shape).copy()
    ok = np.broadcast_to(np.asarray(passed, dtype=bool), shape).copy()
    conf = np.broadcast_to(np.asarray(confirmed, dtype=bool), shape).copy()
    return assign_candidate_states(close, res, ok, conf)


# --- single-day combination table ------------------------------------------


@pytest.mark.parametrize(
    ("close", "resistance", "expected"),
    [
        (99.0, 100.0, PRE),  # below the level
        (100.0, 100.0, PRE),  # exactly equal: strict > (ADR-014) -> still pre
        (100.01, 100.0, WATCH),  # one tick (0.01) above
        (np.nextafter(100.0, 200.0), 100.0, WATCH),  # smallest float above
    ],
)
def test_state_passed_by_close_vs_resistance(close, resistance, expected):
    out = _run([[close]], resistance)
    assert out.state.tolist() == [[expected]]
    assert out.confirmed_day_idx.tolist() == [UNAVAILABLE]


@pytest.mark.parametrize("close", [50.0, 100.0, 150.0])
@pytest.mark.parametrize("confirmed", [False, True])
def test_state_mandatory_failed_any_close_or_flag_is_none(close, confirmed):
    out = _run([[close]], 100.0, passed=False, confirmed=confirmed)
    assert out.state.tolist() == [[None]]
    assert out.confirmed_day_idx.tolist() == [UNAVAILABLE]


@pytest.mark.parametrize(
    ("close", "resistance"),
    [
        (NAN, 100.0),
        (INF, 100.0),
        (-INF, 100.0),
        (101.0, NAN),
        (101.0, INF),
        (99.0, -INF),
    ],
)
@pytest.mark.parametrize("confirmed", [False, True])
def test_state_unknown_close_or_resistance_is_none(close, resistance, confirmed):
    out = _run([[close]], resistance, passed=True, confirmed=confirmed)
    assert out.state.tolist() == [[None]]
    assert out.confirmed_day_idx.tolist() == [UNAVAILABLE]


# --- confirmation ------------------------------------------------------------


def test_confirmed_on_candidate_day_sticks_through_drop_and_failed_checks():
    # Day 1 confirms (candidate: passed, 102 > 100). Day 2 close 90 < 100,
    # day 3 checks fail, day 4 close NaN: all stay confirmed from day 1.
    out = _run(
        [[99.0, 102.0, 90.0, 101.0, NAN]],
        passed=[[True, True, True, False, True]],
        confirmed=[[False, True, False, False, False]],
    )
    assert out.state.tolist() == [[PRE, CONF, CONF, CONF, CONF]]
    assert out.confirmed_day_idx.tolist() == [1]


def test_confirmed_flag_on_pre_breakout_day_still_confirms():
    # Line 1 only needs the candidate gate; close 99 <= 100 is a candidate.
    out = _run([[99.0, 98.0]], confirmed=[[True, False]])
    assert out.state.tolist() == [[CONF, CONF]]
    assert out.confirmed_day_idx.tolist() == [0]


def test_confirmed_flag_on_non_candidate_day_is_ignored():
    # Day 1 flag but checks fail -> None, no confirmation.
    out = _run(
        [[99.0, 102.0, 103.0]],
        passed=[[True, False, True]],
        confirmed=[[False, True, False]],
    )
    assert out.state.tolist() == [[PRE, None, WATCH]]
    assert out.confirmed_day_idx.tolist() == [UNAVAILABLE]


def test_confirmed_flag_on_nan_close_day_is_ignored_until_later_candidate_day():
    # Day 0 flag on NaN close is ignored; day 2 flag on a candidate confirms.
    out = _run(
        [[NAN, 102.0, 103.0, 99.0]],
        confirmed=[[True, False, True, False]],
    )
    assert out.state.tolist() == [[None, WATCH, CONF, CONF]]
    assert out.confirmed_day_idx.tolist() == [2]


def test_watch_returns_to_pre_breakout_without_confirmation():
    # 101 > 100 watch, 100 == 100 pre, 99 pre, 101 watch.
    out = _run([[101.0, 100.0, 99.0, 101.0]])
    assert out.state.tolist() == [[WATCH, PRE, PRE, WATCH]]


# --- synthetic transition path --------------------------------------------


def _synthetic_closes() -> np.ndarray:
    # 2024-01-01 is a Monday; volatility 0 makes every close exact.
    spec = SeriesSpec(
        start=date(2024, 1, 1),
        seed=7,
        segments=(
            Flat(5, 0.0),  # week 1, days 0-4: close 100 (BASE_PRICE)
            Trend(1, 0.02, 0.0),  # day 5: 102
            Flat(4, 0.0),  # days 6-9: 102
            Trend(1, -0.03, 0.0),  # day 10: 102 * 0.97 = 98.94
            Flat(4, 0.0),  # days 11-14: 98.94
            Trend(1, 0.05, 0.0),  # day 15: 98.94 * 1.05 = 103.887
            Flat(4, 0.0),  # days 16-19: 103.887
            Trend(1, -0.10, 0.0),  # day 20: 103.887 * 0.9 = 93.4983
            Flat(4, 0.0),  # days 21-24: 93.4983
        ),
    )
    series = generate(spec)
    assert series.metadata["synthetic"] is True
    return np.array([[bar.close for bar in series.bars]])


def test_synthetic_five_weeks_pre_watch_pre_watch_confirmed():
    close = _synthetic_closes()
    assert close.shape == (1, 25)
    passed = np.ones_like(close, dtype=bool)
    passed[0, 22] = False  # checks fail after confirmation: stays confirmed
    confirmed = np.zeros_like(close, dtype=bool)
    confirmed[0, 19] = True  # Friday of week 4, a completed week confirms
    out = assign_candidate_states(
        close, np.full_like(close, 100.0), passed, confirmed
    )
    expected = (
        [PRE] * 5  # week 1: close 100 == 100, equal is pre
        + [WATCH] * 5  # week 2: 102 > 100
        + [PRE] * 5  # week 3: 98.94 <= 100
        + [WATCH] * 4  # week 4 Mon-Thu: 103.887 > 100
        + [CONF] * 6  # day 19 confirms; week 5 falls to 93.5 and still CONF
    )
    assert out.state[0].tolist() == expected
    assert out.confirmed_day_idx.tolist() == [19]


# --- no look-ahead, row independence, validation -------------------------


def _random_inputs(seed: int, n_tickers: int = 3, n_days: int = 30):
    rng = np.random.default_rng(seed)
    close = rng.uniform(95.0, 105.0, (n_tickers, n_days))
    close[rng.random((n_tickers, n_days)) < 0.1] = NAN
    resistance = np.full((n_tickers, n_days), 100.0)
    passed = rng.random((n_tickers, n_days)) < 0.8
    confirmed = rng.random((n_tickers, n_days)) < 0.1
    return close, resistance, passed, confirmed


@pytest.mark.parametrize("t", [0, 5, 14, 28])
def test_no_look_ahead_later_days_appended_or_altered(t):
    close, res, ok, conf = _random_inputs(seed=1)
    full = assign_candidate_states(close, res, ok, conf)

    truncated = assign_candidate_states(
        close[:, : t + 1], res[:, : t + 1], ok[:, : t + 1], conf[:, : t + 1]
    )
    altered_close, altered_conf = close.copy(), conf.copy()
    altered_close[:, t + 1 :] = 1000.0
    altered_conf[:, t + 1 :] = True
    altered = assign_candidate_states(altered_close, res, ok, altered_conf)

    assert truncated.state.tolist() == full.state[:, : t + 1].tolist()
    assert altered.state[:, : t + 1].tolist() == full.state[:, : t + 1].tolist()


def test_rows_are_independent():
    a = ([[99.0, 101.0, 102.0, 98.0]], [[False, False, True, False]])
    b = ([[101.0, 99.0, 100.0, 103.0]], [[False, False, False, False]])
    sep_a = _run(a[0], confirmed=a[1])
    sep_b = _run(b[0], confirmed=b[1])
    both = _run(a[0] + b[0], confirmed=a[1] + b[1])
    # a: pre, watch, conf (day 2), conf. b: watch, pre, pre (equal), watch.
    assert sep_a.state.tolist() == [[PRE, WATCH, CONF, CONF]]
    assert sep_b.state.tolist() == [[WATCH, PRE, PRE, WATCH]]
    assert both.state.tolist() == sep_a.state.tolist() + sep_b.state.tolist()
    assert both.confirmed_day_idx.tolist() == [2, UNAVAILABLE]


def test_inputs_are_not_mutated():
    close, res, ok, conf = _random_inputs(seed=2)
    copies = [a.copy() for a in (close, res, ok, conf)]
    assign_candidate_states(close, res, ok, conf)
    for original, copy in zip((close, res, ok, conf), copies, strict=True):
        np.testing.assert_array_equal(original, copy)


def test_result_is_frozen():
    out = _run([[99.0]])
    assert isinstance(out, CandidateStates)
    with pytest.raises(AttributeError):
        out.state = None  # type: ignore[misc]


def test_shape_mismatch_raises():
    close = np.full((1, 3), 99.0)
    with pytest.raises(ValueError, match="shape mismatch: resistance"):
        assign_candidate_states(
            close,
            np.full((1, 2), 100.0),
            np.ones((1, 3), dtype=bool),
            np.zeros((1, 3), dtype=bool),
        )


@pytest.mark.parametrize("bad", ["close", "resistance", "passed", "confirmed"])
def test_not_2d_raises(bad):
    arrays = {
        "close": np.full((1, 3), 99.0),
        "resistance": np.full((1, 3), 100.0),
        "passed": np.ones((1, 3), dtype=bool),
        "confirmed": np.zeros((1, 3), dtype=bool),
    }
    arrays[bad] = arrays[bad][0]  # 1-D
    with pytest.raises(ValueError, match="must be 2-D"):
        assign_candidate_states(*arrays.values())


def test_non_bool_flags_raise():
    # A float NaN flag would cast to True; unknown input must not pass.
    with pytest.raises(ValueError, match="mandatory_passed must be a bool array"):
        assign_candidate_states(
            np.full((1, 1), 99.0),
            np.full((1, 1), 100.0),
            np.array([[NAN]]),
            np.zeros((1, 1), dtype=bool),
        )


def test_zero_days_gives_empty_result():
    out = assign_candidate_states(
        np.empty((2, 0)),
        np.empty((2, 0)),
        np.empty((2, 0), dtype=bool),
        np.empty((2, 0), dtype=bool),
    )
    assert out.state.shape == (2, 0)
    assert out.confirmed_day_idx.tolist() == [UNAVAILABLE, UNAVAILABLE]
