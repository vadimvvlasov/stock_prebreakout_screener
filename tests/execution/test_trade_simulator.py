"""Tests for the daily walk-forward trade simulator (task 49, ADR-021).

Synthetic data (synthetic=True), built by hand. Shared setup:

* sessions are the weekdays from Mon 2024-01-01 (index 0 = entry session);
* entry 100, stop 96, target 108 (R = 4, target = 100 + 2 * 4);
* horizon end = 2024-01-01 + 84 days = Mon 2024-03-25. The weekdays from
  Tue 01-02 to Mon 03-25 are 12 full weeks = 60 sessions, so the horizon
  sessions are indices 1..60 and index 60 is 2024-03-25;
* a neutral bar is open 100, high 101, low 99, close 100: no level is hit.

All prices are multiples of 0.25 (exact in binary floating point); one tick is
0.25.
"""

import math
from datetime import date, timedelta

import numpy as np
import pytest

from screener.data.panel_loader import VALID, Panel
from screener.domain import EntryStatus, SimulationStatus, TradeOutcome
from screener.domain.enums import AdjustmentMode
from screener.execution.trade_entry import TradeEntries
from screener.execution.trade_simulator import (
    DEFAULT_HORIZON_WEEKS,
    NO_DAY,
    bar_exit,
    simulate_trades,
)

SYNTHETIC = True
START = date(2024, 1, 1)
ENTRY, STOP, TARGET = 100.0, 96.0, 108.0
NEUTRAL = (100.0, 101.0, 99.0, 100.0)
HORIZON_END = date(2024, 3, 25)
LAST_HORIZON_IDX = 60
FULL = 70  # sessions: well past the horizon end


def _weekdays(n):
    days, day = [], START
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return tuple(days)


def _panel(n_days=FULL, bars=None, *, n_tickers=1, mode=AdjustmentMode.SPLIT_ADJUSTED):
    """Every ticker gets neutral bars; ``bars`` maps (row, day) or day -> OHLC."""
    grid = np.empty((4, n_tickers, n_days))
    for k, value in enumerate(NEUTRAL):
        grid[k] = value
    for key, ohlc in (bars or {}).items():
        row, day = key if isinstance(key, tuple) else (0, key)
        grid[:, row, day] = ohlc
    return Panel(
        tickers=tuple(f"T{i}" for i in range(n_tickers)),
        dates=_weekdays(n_days),
        open=grid[0].copy(),
        high=grid[1].copy(),
        low=grid[2].copy(),
        close=grid[3].copy(),
        volume=np.ones((n_tickers, n_days)),
        quality=np.full((n_tickers, n_days), VALID, dtype=np.int8),
        mode=mode,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )


def _entries(statuses, stop=STOP, target=TARGET):
    n = len(statuses)
    status = np.empty(n, dtype=object)
    status[:] = list(statuses)
    entered = np.array([s == EntryStatus.ENTERED for s in statuses])
    return TradeEntries(
        status=status,
        entry=np.full(n, ENTRY),
        stop=np.full(n, stop),
        risk=np.where(entered, target - stop, np.nan) if n else np.empty(0),
        target=np.where(entered, target, np.nan) if n else np.empty(0),
        signal_close=np.full(n, 103.0),
    )


def _one(panel, entry_day=0, row=0, **kwargs):
    """Simulate one entered trade and return its scalar fields."""
    result = simulate_trades(
        _entries([EntryStatus.ENTERED]),
        np.array([row]),
        np.array([entry_day]),
        panel,
        **kwargs,
    )
    return {
        "status": result.status[0],
        "outcome": result.outcome[0],
        "exit_day_idx": int(result.exit_day_idx[0]),
        "exit_date": result.exit_date[0],
        "exit_price": float(result.exit_price[0]),
        "horizon_end_date": result.horizon_end_date[0],
    }


def _closed(outcome, day, price):
    return {
        "status": SimulationStatus.CLOSED,
        "outcome": outcome,
        "exit_day_idx": day,
        "exit_date": _weekdays(FULL)[day],
        "exit_price": price,
        "horizon_end_date": HORIZON_END,
    }


def _assert_time_exit(got, price=NEUTRAL[3]):
    # time exit at the close of the last horizon session (ADR-022); a neutral
    # last bar closes at 100
    assert got["status"] == SimulationStatus.CLOSED
    assert got["outcome"] == TradeOutcome.TIME_EXIT
    assert got["exit_day_idx"] == LAST_HORIZON_IDX
    assert got["exit_date"] == HORIZON_END
    assert got["exit_price"] == price
    assert got["horizon_end_date"] == HORIZON_END


# --- setup sanity ----------------------------------------------------------------


def test_default_horizon_is_twelve_weeks():
    assert DEFAULT_HORIZON_WEEKS == 12


def test_fixture_last_horizon_session_is_horizon_end():
    days = _weekdays(FULL)
    assert days[LAST_HORIZON_IDX] == HORIZON_END
    assert days[LAST_HORIZON_IDX + 1] == date(2024, 3, 26)


# --- intraday hits -----------------------------------------------------------------


def test_target_hit_intraday_exits_at_target():
    # day 3: open 100 inside, high 108.5 >= 108, low 99 > 96 -> target at 108
    got = _one(_panel(bars={3: (100.0, 108.5, 99.0, 107.0)}))
    assert got == _closed(TradeOutcome.TARGET, 3, 108.0)


def test_stop_hit_intraday_exits_at_stop():
    # day 4: open 100 inside, low 95 <= 96, high 101 < 108 -> stop at 96
    got = _one(_panel(bars={4: (100.0, 101.0, 95.0, 97.0)}))
    assert got == _closed(TradeOutcome.STOP, 4, 96.0)


def test_no_hit_through_horizon_is_time_exit_at_last_horizon_close():
    # last horizon bar (index 60): open 102, high 104, low 101, close 103 hits
    # neither 96 nor 108 -> time exit at its close 103
    got = _one(_panel(bars={LAST_HORIZON_IDX: (102.0, 104.0, 101.0, 103.0)}))
    _assert_time_exit(got, price=103.0)


def test_time_exit_at_a_loss_stays_time_exit():
    # last horizon close 97.5 < entry 100 (stop 96 not reached: low 97) ->
    # still outcome time_exit, not stop
    got = _one(_panel(bars={LAST_HORIZON_IDX: (98.0, 99.0, 97.0, 97.5)}))
    _assert_time_exit(got, price=97.5)


def test_time_exit_ignores_closes_after_the_horizon():
    # the close of index 61 (first session after the horizon) is not used
    got = _one(_panel(bars={LAST_HORIZON_IDX + 1: (100.0, 101.0, 99.0, 100.5)}))
    _assert_time_exit(got, price=100.0)


def test_same_bar_stop_and_target_resolves_to_stop():
    # day 2: open 100 inside, low 95 <= 96 and high 109 >= 108 -> stop at 96
    got = _one(_panel(bars={2: (100.0, 109.0, 95.0, 100.0)}))
    assert got == _closed(TradeOutcome.STOP, 2, 96.0)


# --- gaps --------------------------------------------------------------------------


def test_gap_down_through_stop_exits_at_open_below_stop():
    # day 5: open 94 <= 96 -> stop at the open 94, worse than the stop level
    got = _one(_panel(bars={5: (94.0, 95.0, 93.0, 94.5)}))
    assert got == _closed(TradeOutcome.STOP, 5, 94.0)


def test_gap_up_through_target_exits_at_open_above_target():
    # day 5: open 110 >= 108 -> target at the open 110, not the level 108
    got = _one(_panel(bars={5: (110.0, 112.0, 109.0, 111.0)}))
    assert got == _closed(TradeOutcome.TARGET, 5, 110.0)


def test_gap_down_wins_over_high_above_target_on_same_bar():
    # open 95 <= 96 is checked first, even though high 109 >= 108
    got = _one(_panel(bars={5: (95.0, 109.0, 94.0, 100.0)}))
    assert got == _closed(TradeOutcome.STOP, 5, 95.0)


def test_gap_up_wins_over_low_below_stop_on_same_bar():
    # open 109 >= 108 is rule 2, before the intraday stop check (low 95 <= 96)
    got = _one(_panel(bars={5: (109.0, 110.0, 95.0, 100.0)}))
    assert got == _closed(TradeOutcome.TARGET, 5, 109.0)


# --- level boundaries (at the level, one tick inside, one tick beyond) ---------------


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        # open vs stop 96
        ((96.0, 97.0, 96.0, 96.5), (TradeOutcome.STOP, 96.0)),  # at: gap rule
        ((96.25, 97.0, 96.25, 96.5), None),  # one tick inside: no hit
        ((95.75, 97.0, 95.75, 96.5), (TradeOutcome.STOP, 95.75)),  # beyond
        # open vs target 108
        ((108.0, 108.5, 107.5, 108.0), (TradeOutcome.TARGET, 108.0)),  # at
        ((107.75, 107.75, 107.5, 107.5), None),  # one tick inside: no hit
        ((108.25, 108.5, 108.0, 108.0), (TradeOutcome.TARGET, 108.25)),  # beyond
        # low vs stop 96, open inside
        ((100.0, 101.0, 96.0, 97.0), (TradeOutcome.STOP, 96.0)),  # at
        ((100.0, 101.0, 96.25, 97.0), None),  # one tick inside
        ((100.0, 101.0, 95.75, 97.0), (TradeOutcome.STOP, 96.0)),  # beyond
        # high vs target 108, open inside
        ((100.0, 108.0, 99.0, 107.0), (TradeOutcome.TARGET, 108.0)),  # at
        ((100.0, 107.75, 99.0, 107.0), None),  # one tick inside
        ((100.0, 108.25, 99.0, 107.0), (TradeOutcome.TARGET, 108.0)),  # beyond
    ],
)
def test_level_boundary_equality_counts_as_hit(bar, expected):
    got = _one(_panel(bars={1: bar}))
    if expected is None:
        _assert_time_exit(got)
    else:
        assert got == _closed(expected[0], 1, expected[1])


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        ((100.0, 101.0, 99.0), None),
        ((96.0, 101.0, 95.0), (TradeOutcome.STOP, 96.0)),
        ((108.0, 109.0, 95.0), (TradeOutcome.TARGET, 108.0)),
        ((100.0, 109.0, 96.0), (TradeOutcome.STOP, 96.0)),
        ((100.0, 108.0, 97.0), (TradeOutcome.TARGET, 108.0)),
    ],
)
def test_bar_exit_rule_table(bar, expected):
    hit = bar_exit(*bar, STOP, TARGET)
    if expected is None:
        assert hit is None
    else:
        assert (hit.outcome, hit.price) == expected


# --- first hit wins, entry day, horizon ----------------------------------------------


def test_first_hit_ends_trade_and_later_sessions_do_not_matter():
    # target on day 3; a stop on day 4 and a missing bar on day 5 come after
    bars = {
        3: (100.0, 108.0, 99.0, 107.0),
        4: (100.0, 101.0, 90.0, 91.0),
        5: (np.nan, np.nan, np.nan, np.nan),
    }
    assert _one(_panel(bars=bars)) == _closed(TradeOutcome.TARGET, 3, 108.0)


def test_entry_day_bar_is_never_checked():
    # entry-day bar: low 80 below the stop, high 120 above the target
    got = _one(_panel(bars={0: (100.0, 120.0, 80.0, 100.0)}))
    _assert_time_exit(got)


def test_hit_on_last_horizon_session_counts():
    got = _one(_panel(bars={LAST_HORIZON_IDX: (100.0, 108.0, 99.0, 107.0)}))
    assert got == _closed(TradeOutcome.TARGET, LAST_HORIZON_IDX, 108.0)


def test_hit_on_first_session_after_horizon_is_ignored():
    got = _one(_panel(bars={LAST_HORIZON_IDX + 1: (100.0, 108.0, 99.0, 107.0)}))
    _assert_time_exit(got)


def test_horizon_weeks_override_shortens_window():
    # 1 week: horizon end Mon 2024-01-08 = index 5; a target on index 6 is outside
    got = _one(_panel(bars={6: (100.0, 108.0, 99.0, 107.0)}), horizon_weeks=1)
    assert got["status"] == SimulationStatus.CLOSED
    assert got["outcome"] == TradeOutcome.TIME_EXIT
    assert (got["exit_day_idx"], got["exit_date"]) == (5, date(2024, 1, 8))
    assert got["horizon_end_date"] == date(2024, 1, 8)


def test_horizon_is_measured_from_the_entry_session():
    # entry on index 5 (Mon 2024-01-08): horizon end 2024-04-01 = index 65
    got = _one(_panel(), entry_day=5)
    assert got["horizon_end_date"] == date(2024, 4, 1)
    assert (got["exit_day_idx"], got["exit_date"]) == (65, date(2024, 4, 1))
    assert got["outcome"] == TradeOutcome.TIME_EXIT


def test_ticker_row_is_used():
    # row 1 hits the target on day 2, row 0 stays neutral
    panel = _panel(n_tickers=2, bars={(1, 2): (100.0, 108.0, 99.0, 107.0)})
    assert _one(panel, row=1) == _closed(TradeOutcome.TARGET, 2, 108.0)
    _assert_time_exit(_one(panel, row=0))


# --- incomplete data -----------------------------------------------------------------


@pytest.mark.parametrize("field", [0, 1, 2, 3], ids=["open", "high", "low", "close"])
@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf, 0.0, -1.0], ids=repr)
def test_unresolved_mid_trade_stops_walk(field, bad):
    bar = list(NEUTRAL)
    bar[field] = bad
    # day 5 bad; a target on day 6 must not be reached
    panel = _panel(bars={5: tuple(bar), 6: (100.0, 108.0, 99.0, 107.0)})
    got = _one(panel)
    assert got["status"] == SimulationStatus.UNRESOLVED
    assert got["outcome"] is None
    assert (got["exit_day_idx"], got["exit_date"]) == (5, date(2024, 1, 8))
    assert math.isnan(got["exit_price"])
    assert got["horizon_end_date"] == HORIZON_END


def test_missing_entry_day_bar_is_not_checked():
    got = _one(_panel(bars={0: (np.nan, np.nan, np.nan, np.nan)}))
    _assert_time_exit(got)


def test_panel_ending_before_horizon_is_open():
    got = _one(_panel(n_days=30))
    assert got == {
        "status": SimulationStatus.OPEN,
        "outcome": None,
        "exit_day_idx": NO_DAY,
        "exit_date": None,
        "exit_price": got["exit_price"],
        "horizon_end_date": HORIZON_END,
    }
    assert math.isnan(got["exit_price"])


def test_panel_ending_exactly_on_horizon_end_is_time_exit():
    # 61 sessions: indices 0..60, the last date is the horizon end
    _assert_time_exit(_one(_panel(n_days=LAST_HORIZON_IDX + 1)))


def test_panel_with_no_session_inside_horizon_is_unresolved():
    # entry 2024-01-01, next panel date 2024-04-01 (> horizon end 03-25)
    days = (START, date(2024, 4, 1))
    c = np.full((1, 2), 100.0)
    panel = Panel(
        tickers=("T0",), dates=days, open=c, high=c, low=c, close=c, volume=c,
        quality=np.full(c.shape, VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED, snapshot_id="s", snapshot_hash="s",
    )  # fmt: skip
    got = _one(panel)
    assert got["status"] == SimulationStatus.UNRESOLVED
    assert (got["outcome"], got["exit_day_idx"], got["exit_date"]) == (
        None,
        NO_DAY,
        None,
    )


# --- not entered --------------------------------------------------------------------


def test_not_entered_signals_are_kept_in_input_order():
    statuses = [
        EntryStatus.GAP_THROUGH_STOP,
        EntryStatus.ENTERED,
        EntryStatus.RISK_TOO_LARGE,
        EntryStatus.ENTRY_UNAVAILABLE,
        EntryStatus.INVALID_LEVELS,
    ]
    panel = _panel(bars={3: (100.0, 108.0, 99.0, 107.0)})
    result = simulate_trades(
        _entries(statuses), np.zeros(5, dtype=int), np.zeros(5, dtype=int), panel
    )
    assert list(result.status) == [
        SimulationStatus.NOT_ENTERED,
        SimulationStatus.CLOSED,
        SimulationStatus.NOT_ENTERED,
        SimulationStatus.NOT_ENTERED,
        SimulationStatus.NOT_ENTERED,
    ]
    assert list(result.outcome) == [None, TradeOutcome.TARGET, None, None, None]
    assert list(result.exit_day_idx) == [NO_DAY, 3, NO_DAY, NO_DAY, NO_DAY]
    assert list(result.exit_date) == [None, date(2024, 1, 4), None, None, None]
    assert list(result.horizon_end_date) == [None, HORIZON_END, None, None, None]
    assert np.isnan(result.exit_price[[0, 2, 3, 4]]).all()
    assert result.exit_price[1] == 108.0


def test_empty_inputs_return_empty_arrays():
    result = simulate_trades(
        _entries([]), np.array([], dtype=int), np.array([], dtype=int), _panel()
    )
    for field in (
        "status",
        "outcome",
        "exit_day_idx",
        "exit_date",
        "exit_price",
        "horizon_end_date",
    ):
        assert getattr(result, field).shape == (0,)


# --- no look-ahead ------------------------------------------------------------------


def _as_lists(result):
    return [
        list(result.status),
        list(result.outcome),
        list(result.exit_day_idx),
        list(result.exit_date),
        [None if math.isnan(p) else p for p in result.exit_price],
        list(result.horizon_end_date),
    ]


def _run(panel, n=1):
    return simulate_trades(
        _entries([EntryStatus.ENTERED] * n),
        np.zeros(n, dtype=int),
        np.zeros(n, dtype=int),
        panel,
    )


@pytest.mark.parametrize(
    "bars",
    [
        {3: (100.0, 108.0, 99.0, 107.0)},  # target
        {4: (100.0, 101.0, 95.0, 97.0)},  # stop
        {},  # time exit
    ],
    ids=["target", "stop", "time_exit"],
)
def test_closed_trade_unchanged_when_sessions_appended_after_exit(bars):
    # the appended sessions would hit the other level if they were read
    short = _panel(n_days=FULL, bars=bars)
    long = _panel(n_days=FULL + 10, bars={**bars, FULL + 2: (100, 120, 80, 100)})
    assert _as_lists(_run(short)) == _as_lists(_run(long))


def test_open_trade_becomes_closed_without_changing_earlier_fields():
    open_result = _run(_panel(n_days=30))
    assert open_result.status[0] == SimulationStatus.OPEN
    closed = _run(_panel(n_days=FULL, bars={40: (100.0, 108.0, 99.0, 107.0)}))
    assert closed.status[0] == SimulationStatus.CLOSED
    assert (closed.outcome[0], closed.exit_day_idx[0]) == (TradeOutcome.TARGET, 40)
    assert closed.horizon_end_date[0] == open_result.horizon_end_date[0]


def test_open_trade_can_become_unresolved_when_sessions_appended():
    gap = (np.nan, np.nan, np.nan, np.nan)
    result = _run(_panel(n_days=FULL, bars={35: gap}))
    assert result.status[0] == SimulationStatus.UNRESOLVED
    assert result.exit_day_idx[0] == 35


# --- validation and purity ----------------------------------------------------------


def test_inputs_are_not_mutated():
    panel = _panel(bars={3: (100.0, 108.0, 99.0, 107.0)})
    entries = _entries([EntryStatus.ENTERED, EntryStatus.RISK_TOO_LARGE])
    ticker_idx = np.array([0, 0])
    entry_day_idx = np.array([0, 1])
    snapshot = [
        a.copy()
        for a in (
            panel.open, panel.high, panel.low, panel.close,
            entries.stop, entries.target, entries.status,
            ticker_idx, entry_day_idx,
        )
    ]  # fmt: skip
    simulate_trades(entries, ticker_idx, entry_day_idx, panel)
    after = (
        panel.open, panel.high, panel.low, panel.close,
        entries.stop, entries.target, entries.status,
        ticker_idx, entry_day_idx,
    )  # fmt: skip
    for before, now in zip(snapshot, after, strict=True):
        np.testing.assert_array_equal(before, now)


def test_total_return_panel_raises_value_error():
    with pytest.raises(ValueError, match="split_adjusted or raw"):
        _one(_panel(mode=AdjustmentMode.TOTAL_RETURN))


def test_mismatched_index_lengths_raise_value_error():
    with pytest.raises(ValueError, match="shape mismatch"):
        simulate_trades(
            _entries([EntryStatus.ENTERED]), np.array([0]), np.array([0, 0]), _panel()
        )


def test_entries_length_mismatch_raises_value_error():
    with pytest.raises(ValueError, match="shape mismatch: entries"):
        simulate_trades(
            _entries([EntryStatus.ENTERED]),
            np.array([0, 0]),
            np.array([0, 0]),
            _panel(),
        )


def test_two_dimensional_index_raises_value_error():
    with pytest.raises(ValueError, match="ticker_idx must be 1-D"):
        simulate_trades(
            _entries([EntryStatus.ENTERED]), np.array([[0]]), np.array([0]), _panel()
        )


def test_float_index_raises_value_error():
    with pytest.raises(ValueError, match="entry_day_idx must hold integers"):
        simulate_trades(
            _entries([EntryStatus.ENTERED]), np.array([0]), np.array([0.0]), _panel()
        )


@pytest.mark.parametrize("bad", [-1, 1])
def test_ticker_idx_out_of_range_raises_value_error(bad):
    with pytest.raises(ValueError, match="ticker_idx out of range"):
        _one(_panel(), row=bad)


@pytest.mark.parametrize("bad", [-1, FULL])
def test_entry_day_idx_out_of_range_raises_value_error(bad):
    with pytest.raises(ValueError, match="entry_day_idx out of range"):
        _one(_panel(), entry_day=bad)


def test_out_of_range_index_raises_even_for_not_entered_signal():
    with pytest.raises(ValueError, match="entry_day_idx out of range"):
        simulate_trades(
            _entries([EntryStatus.GAP_THROUGH_STOP]),
            np.array([0]),
            np.array([FULL]),
            _panel(),
        )


@pytest.mark.parametrize("bad", [0, -1, 1.5, True], ids=repr)
def test_bad_horizon_weeks_raises_value_error(bad):
    with pytest.raises(ValueError, match="horizon_weeks"):
        _one(_panel(), horizon_weeks=bad)


@pytest.mark.parametrize(
    ("stop", "target"),
    [(np.nan, TARGET), (STOP, np.nan), (STOP, STOP), (0.0, TARGET)],
    ids=["stop_nan", "target_nan", "target_eq_stop", "stop_zero"],
)
def test_entered_signal_with_invalid_levels_raises_value_error(stop, target):
    with pytest.raises(ValueError, match="entered trade needs"):
        simulate_trades(
            _entries([EntryStatus.ENTERED], stop=stop, target=target),
            np.array([0]),
            np.array([0]),
            _panel(),
        )


def test_result_is_frozen():
    result = _run(_panel())
    with pytest.raises(AttributeError):
        result.exit_price = np.array([0.0])
