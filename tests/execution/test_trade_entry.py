"""Tests for trade entry, stop and target (task 48, ADR-020).

Shared hand-computed setup: resistance 100, Weekly ATR 4, signal close 103.
Stop = 100 - 1.0 * 4 = 96. Risk cap = 3.0 * 4 = 12. All values below are
exact in binary floating point (multiples of 0.25).
"""

import math
import warnings

import numpy as np
import pytest

from screener.domain import EntryStatus
from screener.execution.trade_entry import (
    DEFAULT_MAX_RISK_ATR,
    DEFAULT_STOP_ATR,
    DEFAULT_TARGET_R,
    compute_trade_entries,
)

RESISTANCE = 100.0
ATR = 4.0
SIGNAL_CLOSE = 103.0
STOP = 96.0  # 100 - 1.0 * 4


def _one(
    entry_open,
    *,
    resistance=RESISTANCE,
    atr=ATR,
    signal_close=SIGNAL_CLOSE,
    **kwargs,
):
    """Run one signal and return its scalar fields."""
    result = compute_trade_entries(
        np.array([signal_close]),
        np.array([resistance]),
        np.array([atr]),
        np.array([entry_open]),
        **kwargs,
    )
    return {
        "status": result.status[0],
        "entry": result.entry[0],
        "stop": result.stop[0],
        "risk": result.risk[0],
        "target": result.target[0],
        "signal_close": result.signal_close[0],
    }


def _nan(value):
    return math.isnan(value)


# --- defaults and parameters -------------------------------------------------


def test_defaults_are_spec_values():
    assert (DEFAULT_STOP_ATR, DEFAULT_TARGET_R, DEFAULT_MAX_RISK_ATR) == (
        1.0,
        2.0,
        3.0,
    )


@pytest.mark.parametrize("param", ["stop_atr", "target_r", "max_risk_atr"])
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf, 0.0, -1.0], ids=repr)
def test_bad_parameter_raises_value_error(param, bad):
    with pytest.raises(ValueError, match=param):
        _one(103.5, **{param: bad})


# --- shape validation ----------------------------------------------------------


def test_two_dimensional_input_raises_value_error():
    two_d = np.array([[100.0]])
    one_d = np.array([100.0])
    with pytest.raises(ValueError, match="resistance must be 1-D"):
        compute_trade_entries(one_d, two_d, one_d, one_d)


def test_scalar_input_raises_value_error():
    one_d = np.array([100.0])
    with pytest.raises(ValueError, match="entry_open must be 1-D"):
        compute_trade_entries(one_d, one_d, one_d, np.float64(100.0))


def test_length_mismatch_raises_value_error():
    one = np.array([100.0])
    two = np.array([100.0, 100.0])
    with pytest.raises(ValueError, match="shape mismatch: weekly_atr"):
        compute_trade_entries(one, one, two, one)


def test_empty_inputs_return_empty_arrays():
    empty = np.array([], dtype=np.float64)
    result = compute_trade_entries(empty, empty, empty, empty)
    for field in ("status", "entry", "stop", "risk", "target", "signal_close"):
        assert getattr(result, field).shape == (0,)


def test_inputs_are_not_mutated():
    signal_close = np.array([103.0, np.nan, 103.0])
    resistance = np.array([100.0, 100.0, np.nan])
    atr = np.array([4.0, 4.0, 4.0])
    entry_open = np.array([95.0, 108.25, 103.5])
    copies = [a.copy() for a in (signal_close, resistance, atr, entry_open)]
    result = compute_trade_entries(signal_close, resistance, atr, entry_open)
    for original, copy in zip(
        (signal_close, resistance, atr, entry_open), copies, strict=True
    ):
        np.testing.assert_array_equal(original, copy)
    assert result.signal_close is not signal_close


def test_result_is_frozen():
    result = compute_trade_entries(*(np.array([1.0]),) * 4)
    with pytest.raises(AttributeError):
        result.stop = np.array([0.0])


# --- levels --------------------------------------------------------------------


def test_normal_entry_gives_spec_levels():
    # entry 103.5, R = 103.5 - 96 = 7.5, target = 103.5 + 2 * 7.5 = 118.5
    got = _one(103.5)
    assert got == {
        "status": EntryStatus.ENTERED,
        "entry": 103.5,
        "stop": 96.0,
        "risk": 7.5,
        "target": 118.5,
        "signal_close": 103.0,
    }


def test_gap_up_entry_uses_real_open_not_signal_close():
    # entry 106, R = 106 - 96 = 10, target = 106 + 20 = 126
    got = _one(106.0)
    assert got == {
        "status": EntryStatus.ENTERED,
        "entry": 106.0,
        "stop": 96.0,
        "risk": 10.0,
        "target": 126.0,
        "signal_close": 103.0,
    }


def test_gap_down_entry_above_stop_enters_with_small_risk():
    # entry 97, R = 97 - 96 = 1, target = 97 + 2 = 99
    got = _one(97.0)
    assert (got["status"], got["entry"], got["risk"], got["target"]) == (
        EntryStatus.ENTERED,
        97.0,
        1.0,
        99.0,
    )


@pytest.mark.parametrize("entry_open", [103.5, 106.0, 96.0, 108.25, np.nan, -1.0])
def test_stop_does_not_depend_on_entry_open(entry_open):
    # stop = 100 - 4 = 96 whatever the next open is
    assert _one(entry_open)["stop"] == STOP


def test_custom_stop_and_target_multiples_apply():
    # stop = 100 - 0.5 * 4 = 98, R = 103.5 - 98 = 5.5, target = 103.5 + 3 * 5.5 = 120
    got = _one(103.5, stop_atr=0.5, target_r=3.0)
    assert (got["stop"], got["risk"], got["target"]) == (98.0, 5.5, 120.0)


@pytest.mark.parametrize(
    "entry_open", [103.5, 96.0, 108.25, np.nan], ids=["entered", "gap", "risk", "na"]
)
def test_signal_close_passed_through_for_every_status(entry_open):
    assert _one(entry_open)["signal_close"] == 103.0


@pytest.mark.parametrize("signal_close", [np.nan, np.inf, -np.inf], ids=repr)
def test_non_finite_signal_close_does_not_change_status(signal_close):
    got = _one(103.5, signal_close=signal_close)
    assert got["status"] == EntryStatus.ENTERED
    assert (got["entry"], got["risk"], got["target"]) == (103.5, 7.5, 118.5)
    np.testing.assert_equal(got["signal_close"], signal_close)


# --- gap through stop ---------------------------------------------------------


@pytest.mark.parametrize(
    ("entry_open", "status"),
    [
        (96.0, EntryStatus.GAP_THROUGH_STOP),  # at the stop
        (95.75, EntryStatus.GAP_THROUGH_STOP),  # one step below
        (96.25, EntryStatus.ENTERED),  # one step above
    ],
)
def test_gap_through_stop_boundary(entry_open, status):
    assert _one(entry_open)["status"] == status


def test_open_just_above_stop_gives_small_valid_risk():
    # R = 96.25 - 96 = 0.25, target = 96.25 + 0.5 = 96.75
    got = _one(96.25)
    assert (got["risk"], got["target"]) == (0.25, 96.75)


def test_gap_through_stop_keeps_open_and_stop_without_trade_levels():
    got = _one(95.75)
    assert (got["entry"], got["stop"]) == (95.75, 96.0)
    assert _nan(got["risk"]) and _nan(got["target"])


# --- risk too large -------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry_open", "status"),
    [
        (108.0, EntryStatus.ENTERED),  # R 12 == cap 3 * 4, allowed
        (108.25, EntryStatus.RISK_TOO_LARGE),  # R 12.25, one step above
        (107.75, EntryStatus.ENTERED),  # R 11.75, one step below
    ],
)
def test_risk_cap_boundary(entry_open, status):
    assert _one(entry_open)["status"] == status


def test_risk_equal_to_cap_enters_with_target():
    # R = 108 - 96 = 12, target = 108 + 24 = 132
    got = _one(108.0)
    assert (got["risk"], got["target"]) == (12.0, 132.0)


def test_risk_too_large_keeps_open_stop_and_risk_without_target():
    got = _one(108.25)
    assert (got["entry"], got["stop"], got["risk"]) == (108.25, 96.0, 12.25)
    assert _nan(got["target"])


def test_max_risk_atr_override_moves_the_boundary():
    # cap = 4 * 4 = 16 >= R 12.25, target = 108.25 + 24.5 = 132.75
    got = _one(108.25, max_risk_atr=4.0)
    assert (got["status"], got["target"]) == (EntryStatus.ENTERED, 132.75)


# --- unknown or invalid input --------------------------------------------------


@pytest.mark.parametrize(
    ("resistance", "atr"),
    [
        (np.nan, 4.0),
        (np.inf, 4.0),
        (-np.inf, 4.0),
        (0.0, 4.0),
        (-100.0, 4.0),
        (100.0, np.nan),
        (100.0, np.inf),
        (100.0, 0.0),
        (100.0, -4.0),
        (3.0, 4.0),  # stop = 3 - 4 = -1 <= 0
        (4.0, 4.0),  # stop = 4 - 4 = 0 <= 0
    ],
    ids=repr,
)
def test_invalid_levels_never_enter(resistance, atr):
    got = _one(103.5, resistance=resistance, atr=atr)
    assert got["status"] == EntryStatus.INVALID_LEVELS
    assert _nan(got["stop"]) and _nan(got["risk"]) and _nan(got["target"])


def test_smallest_positive_stop_is_valid():
    # stop = 4.25 - 4 = 0.25 > 0; R = 1 - 0.25 = 0.75 <= cap 12, target = 1 + 1.5
    got = _one(1.0, resistance=4.25)
    assert (got["status"], got["stop"], got["risk"], got["target"]) == (
        EntryStatus.ENTERED,
        0.25,
        0.75,
        2.5,
    )


@pytest.mark.parametrize("entry_open", [np.nan, np.inf, -np.inf, 0.0, -103.5], ids=repr)
def test_bad_entry_open_is_entry_unavailable(entry_open):
    got = _one(entry_open)
    assert got["status"] == EntryStatus.ENTRY_UNAVAILABLE
    assert got["stop"] == STOP
    assert _nan(got["entry"]) and _nan(got["risk"]) and _nan(got["target"])


def test_invalid_levels_wins_over_entry_unavailable():
    got = _one(np.nan, atr=np.nan)
    assert got["status"] == EntryStatus.INVALID_LEVELS


def test_entry_unavailable_wins_over_gap_and_risk_checks():
    # a negative open would be "below the stop" if it were treated as a price
    assert _one(-1.0)["status"] == EntryStatus.ENTRY_UNAVAILABLE


# --- independence ---------------------------------------------------------------


def test_signals_are_independent():
    signal_close = np.array([103.0, 103.0, 103.0])
    resistance = np.array([100.0, 100.0, 100.0])
    atr = np.array([4.0, 4.0, 4.0])
    entry_open = np.array([103.5, 106.0, 108.25])
    base = compute_trade_entries(signal_close, resistance, atr, entry_open)

    changed_open = entry_open.copy()
    changed_open[1] = np.nan
    changed_res = resistance.copy()
    changed_res[1] = np.nan
    altered = compute_trade_entries(signal_close, changed_res, atr, changed_open)

    assert altered.status[1] == EntryStatus.INVALID_LEVELS
    for field in ("entry", "stop", "risk", "target", "signal_close"):
        np.testing.assert_array_equal(
            getattr(altered, field)[[0, 2]], getattr(base, field)[[0, 2]]
        )
    assert list(altered.status[[0, 2]]) == [
        EntryStatus.ENTERED,
        EntryStatus.RISK_TOO_LARGE,
    ]


def test_vectorized_result_matches_per_signal_results():
    opens = [103.5, 106.0, 97.0, 96.0, 108.25, np.nan]
    result = compute_trade_entries(
        np.full(6, SIGNAL_CLOSE),
        np.full(6, RESISTANCE),
        np.full(6, ATR),
        np.array(opens),
    )
    assert list(result.status) == [
        EntryStatus.ENTERED,
        EntryStatus.ENTERED,
        EntryStatus.ENTERED,
        EntryStatus.GAP_THROUGH_STOP,
        EntryStatus.RISK_TOO_LARGE,
        EntryStatus.ENTRY_UNAVAILABLE,
    ]
    for i, entry_open in enumerate(opens):
        np.testing.assert_equal(result.target[i], _one(entry_open)["target"])


def test_every_status_element_is_an_entry_status_member():
    # one signal per status, in ADR-020 order of checks
    result = compute_trade_entries(
        np.full(5, SIGNAL_CLOSE),
        np.array([np.nan, 100.0, 100.0, 100.0, 100.0]),
        np.full(5, ATR),
        np.array([103.5, np.nan, 95.75, 108.25, 103.5]),
    )
    assert [type(s) for s in result.status] == [EntryStatus] * 5
    assert [s.value for s in result.status] == [
        "invalid_levels",
        "entry_unavailable",
        "gap_through_stop",
        "risk_too_large",
        "entered",
    ]


def test_extreme_finite_inputs_do_not_warn():
    # stop = 1e308 - 1e308 = 0 -> invalid; second: cap 1e308 * 4 and
    # target 1.7e308 + 10 * R overflow to inf without raising a warning
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = compute_trade_entries(
            np.array([1e308, 1e308]),
            np.array([1e308, 100.0]),
            np.array([1e308, 4.0]),
            np.array([1e308, 1.7e308]),
            target_r=10.0,
            max_risk_atr=1e308,
        )
    assert list(result.status) == [
        EntryStatus.INVALID_LEVELS,
        EntryStatus.ENTERED,
    ]
    assert result.target[1] == np.inf
