"""Corporate events in the simulator (task 51, ADR-023).

Synthetic data. Setup as in test_trade_simulator: weekdays from Mon 2024-01-01
(index 0 = entry), entry 100, stop 96, target 108, horizon end Mon 2024-03-25
(index 60). Index 5 = 2024-01-08, index 10 = 2024-01-15.
"""

import math
from datetime import date

import numpy as np
import pytest

from screener.domain import SimulationStatus, TradeOutcome
from screener.domain.enums import AdjustmentMode
from screener.execution.corporate_events import (
    CorporateEvent,
    EventKind,
    stop_date,
)
from tests.execution.test_trade_simulator import (
    HORIZON_END,
    LAST_HORIZON_IDX,
    NO_DAY,
    START,
    _closed,
    _one,
    _panel,
    _weekdays,
)

SYNTHETIC = True
HIT = (100.0, 108.0, 99.0, 107.0)  # target hit at 108
D5 = date(2024, 1, 8)
D10 = date(2024, 1, 15)


def _event(kind, day, ratio=None):
    return CorporateEvent(kind, day, ratio)


def _split(day):
    return _event(EventKind.SPLIT, day, 2.0)


def _unresolved(got):
    assert got["status"] == SimulationStatus.UNRESOLVED
    assert got["outcome"] is None
    assert math.isnan(got["exit_price"])


# --- split ---------------------------------------------------------------------


def test_split_on_adjusted_panel_gives_same_result_as_no_split():
    panel = _panel(bars={20: HIT})
    assert _one(panel, events=[[_split(D10)]]) == _one(panel)
    assert _one(panel, events=[[_split(D10)]]) == _closed(
        TradeOutcome.TARGET, 20, 108.0
    )


def test_split_on_adjusted_panel_keeps_time_exit_unchanged():
    panel = _panel()
    assert _one(panel, events=[[_split(D10)]]) == _one(panel)


def test_split_on_raw_panel_is_unresolved():
    panel = _panel(mode=AdjustmentMode.RAW)
    _unresolved(_one(panel, events=[[_split(D10)]]))


def test_split_on_raw_panel_after_exit_keeps_closed_result():
    panel = _panel(mode=AdjustmentMode.RAW, bars={3: HIT})
    got = _one(panel, events=[[_split(D10)]])
    assert got == _closed(TradeOutcome.TARGET, 3, 108.0)


def test_raw_panel_without_events_is_simulated():
    assert _one(_panel(mode=AdjustmentMode.RAW))["status"] == SimulationStatus.CLOSED


# --- mergers and delisting -----------------------------------------------------


@pytest.mark.parametrize(
    "kind", [EventKind.CASH_MERGER, EventKind.STOCK_MERGER, EventKind.DELISTING]
)
def test_merger_or_delisting_without_prior_exit_is_unresolved(kind):
    got = _one(_panel(), events=[[_event(kind, D10)]])
    _unresolved(got)
    assert (got["exit_day_idx"], got["exit_date"]) == (NO_DAY, None)
    assert got["horizon_end_date"] == HORIZON_END


def test_delisting_does_not_read_bars_on_or_after_its_date():
    # target on the delisting date itself must not be reached
    got = _one(_panel(bars={10: HIT}), events=[[_event(EventKind.DELISTING, D10)]])
    _unresolved(got)


def test_exit_before_delisting_stays_closed():
    got = _one(_panel(bars={9: HIT}), events=[[_event(EventKind.DELISTING, D10)]])
    assert got == _closed(TradeOutcome.TARGET, 9, 108.0)


def test_delisting_on_horizon_end_makes_time_exit_unresolved():
    got = _one(_panel(), events=[[_event(EventKind.DELISTING, HORIZON_END)]])
    _unresolved(got)


def test_delisting_after_horizon_end_is_ignored():
    day = _weekdays(LAST_HORIZON_IDX + 2)[-1]
    got = _one(_panel(), events=[[_event(EventKind.DELISTING, day)]])
    assert got["outcome"] == TradeOutcome.TIME_EXIT


def test_delisting_beyond_panel_end_keeps_trade_open():
    got = _one(_panel(n_days=30), events=[[_event(EventKind.DELISTING, HORIZON_END)]])
    assert got["status"] == SimulationStatus.OPEN


def test_delisting_with_panel_reaching_event_date_is_unresolved_not_open():
    got = _one(_panel(n_days=30), events=[[_event(EventKind.DELISTING, D10)]])
    _unresolved(got)


def test_earliest_event_decides():
    events = [[_event(EventKind.DELISTING, D10), _event(EventKind.CASH_MERGER, D5)]]
    got = _one(_panel(bars={7: HIT}), events=events)
    _unresolved(got)


# --- missing quote -------------------------------------------------------------


def test_missing_bar_inside_window_is_unresolved_with_bar_session():
    bad = (np.nan,) * 4
    got = _one(_panel(bars={5: bad, 6: HIT}))
    _unresolved(got)
    assert (got["exit_day_idx"], got["exit_date"]) == (5, D5)


def test_missing_bar_after_exit_does_not_change_result():
    bad = (np.nan,) * 4
    got = _one(_panel(bars={3: HIT, 5: bad}))
    assert got == _closed(TradeOutcome.TARGET, 3, 108.0)


# --- event window --------------------------------------------------------------


def test_event_on_entry_date_is_ignored():
    got = _one(_panel(), events=[[_event(EventKind.DELISTING, START)]])
    assert got["outcome"] == TradeOutcome.TIME_EXIT


def test_event_on_horizon_end_date_counts():
    got = _one(_panel(), events=[[_event(EventKind.CASH_MERGER, HORIZON_END)]])
    _unresolved(got)


def test_duplicate_event_kind_on_one_date_raises():
    events = [[_event(EventKind.DELISTING, D10), _event(EventKind.DELISTING, D10)]]
    with pytest.raises(ValueError, match="duplicate delisting"):
        _one(_panel(), events=events)


def test_different_kinds_on_one_date_are_allowed():
    events = [[_event(EventKind.DELISTING, D10), _event(EventKind.CASH_MERGER, D10)]]
    _unresolved(_one(_panel(), events=events))


def test_events_length_mismatch_raises():
    with pytest.raises(ValueError, match="shape mismatch: events"):
        _one(_panel(), events=[[], []])


def test_split_without_ratio_raises():
    with pytest.raises(TypeError, match="ratio"):
        CorporateEvent(EventKind.SPLIT, D10)


@pytest.mark.parametrize("ratio", [0.0, -2.0, math.nan, math.inf])
def test_split_with_bad_ratio_raises(ratio):
    with pytest.raises(ValueError, match="ratio"):
        CorporateEvent(EventKind.SPLIT, D10, ratio)


def test_delisting_with_ratio_raises():
    with pytest.raises(ValueError, match="no ratio"):
        CorporateEvent(EventKind.DELISTING, D10, 2.0)


def test_stop_date_ignores_split_on_adjusted_panel():
    got = stop_date([_split(D10)], START, HORIZON_END, AdjustmentMode.SPLIT_ADJUSTED)
    assert got is None
