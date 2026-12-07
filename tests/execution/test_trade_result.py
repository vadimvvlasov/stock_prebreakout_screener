"""Tests for the trade result after costs and dividends (task 50, ADR-022).

Synthetic data (synthetic=True), built by hand. Shared trade: entry 100,
stop 96, R = 4, target 108. Entry on Mon 2024-01-01, exit on Thu 2024-01-04
unless a test says otherwise. Default model: s = 10 / 10_000 = 0.001, c = 0,
so entry_fill = 100 * 1.001 = 100.1.
"""

import math
from datetime import date, timedelta

import numpy as np
import pytest

from screener.data.panel_loader import VALID, Panel
from screener.domain import EntryStatus, SimulationStatus, TradeOutcome
from screener.domain.enums import AdjustmentMode
from screener.execution.dividends import DividendEvent
from screener.execution.execution_model import DEFAULT_EXECUTION_MODEL, ExecutionModel
from screener.execution.trade_entry import TradeEntries
from screener.execution.trade_result import VALUE_FIELDS, compute_trade_results
from screener.execution.trade_simulator import NO_DAY, TradeSimulation, simulate_trades

SYNTHETIC = True
ENTRY, STOP, RISK, TARGET = 100.0, 96.0, 4.0, 108.0
ENTRY_DATE = date(2024, 1, 1)
EXIT_DATE = date(2024, 1, 4)


def _entries(n=1, *, entry=ENTRY, risk=RISK, status=EntryStatus.ENTERED):
    st = np.empty(n, dtype=object)
    st[:] = [status] * n
    return TradeEntries(
        status=st,
        entry=np.full(n, entry),
        stop=np.full(n, STOP),
        risk=np.full(n, risk),
        target=np.full(n, TARGET),
        signal_close=np.full(n, 103.0),
    )


def _objects(values):
    arr = np.empty(len(values), dtype=object)
    arr[:] = list(values)
    return arr


def _simulation(rows):
    """rows: (status, outcome, exit_date, exit_price) per signal."""
    return TradeSimulation(
        status=_objects([r[0] for r in rows]),
        outcome=_objects([r[1] for r in rows]),
        exit_day_idx=np.array(
            [3 if r[0] == SimulationStatus.CLOSED else NO_DAY for r in rows],
            dtype=np.int64,
        ),
        exit_date=_objects([r[2] for r in rows]),
        exit_price=np.array([r[3] for r in rows], dtype=np.float64),
        horizon_end_date=_objects([date(2024, 3, 25)] * len(rows)),
    )


def _closed(outcome, price, exit_date=EXIT_DATE):
    return (SimulationStatus.CLOSED, outcome, exit_date, price)


def _one(
    outcome, price, *, dividends=(), model=DEFAULT_EXECUTION_MODEL, exit_date=EXIT_DATE
):
    result = compute_trade_results(
        _entries(),
        _simulation([_closed(outcome, price, exit_date)]),
        [ENTRY_DATE],
        [list(dividends)],
        model=model,
    )
    return {name: float(getattr(result, name)[0]) for name in VALUE_FIELDS} | {
        "outcome": result.outcome[0],
        "status": result.status[0],
        "model_version": result.model_version,
    }


# --- hand-computed reference cases --------------------------------------------------


def test_target_at_level_reference_case():
    got = _one(TradeOutcome.TARGET, TARGET)
    # entry_fill 100 * 1.001 = 100.1; exit_fill 108 * 0.999 = 107.892
    assert got["entry_fill"] == pytest.approx(100.1)
    assert got["exit_fill"] == pytest.approx(107.892)
    # gross 108 - 100 = 8, gross_r 8 / 4 = 2
    assert got["gross_pnl"] == pytest.approx(8.0)
    assert got["gross_r"] == pytest.approx(2.0)
    # net 107.892 - 100.1 = 7.792, net_r 7.792 / 4 = 1.948
    assert got["net_pnl"] == pytest.approx(7.792)
    assert got["net_r"] == pytest.approx(1.948)
    # net_return 7.792 / 100.1
    assert got["net_return"] == pytest.approx(7.792 / 100.1)
    assert got["commission"] == 0.0
    assert got["dividends"] == 0.0
    assert got["status"] == SimulationStatus.CLOSED
    assert got["model_version"] == "exec-v1"


def test_target_with_dividend_inside_window():
    got = _one(
        TradeOutcome.TARGET, TARGET, dividends=[DividendEvent(date(2024, 1, 2), 0.5)]
    )
    # 7.792 + 0.5 = 8.292; 8.292 / 4 = 2.073; gross_r unchanged at 2
    assert got["dividends"] == pytest.approx(0.5)
    assert got["net_pnl"] == pytest.approx(8.292)
    assert got["net_r"] == pytest.approx(2.073)
    assert got["gross_r"] == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("ex_date", "dividends", "net_pnl"),
    [
        (date(2023, 12, 29), 0.0, 7.792),  # before the entry
        (ENTRY_DATE, 0.0, 7.792),  # on the entry date: not counted
        (date(2024, 1, 3), 0.5, 8.292),  # inside
        (EXIT_DATE, 0.5, 8.292),  # on the exit date: counted
        (date(2024, 1, 5), 0.0, 7.792),  # one day after the exit
    ],
    ids=["before_entry", "on_entry", "inside", "on_exit", "after_exit"],
)
def test_dividend_window_boundaries(ex_date, dividends, net_pnl):
    got = _one(TradeOutcome.TARGET, TARGET, dividends=[DividendEvent(ex_date, 0.5)])
    assert got["dividends"] == pytest.approx(dividends)
    assert got["net_pnl"] == pytest.approx(net_pnl)


def test_two_dividends_in_window_are_summed():
    events = [DividendEvent(date(2024, 1, 2), 0.25), DividendEvent(EXIT_DATE, 0.5)]
    got = _one(TradeOutcome.TARGET, TARGET, dividends=events)
    # 0.25 + 0.5 = 0.75; 7.792 + 0.75 = 8.542
    assert got["dividends"] == pytest.approx(0.75)
    assert got["net_pnl"] == pytest.approx(8.542)


@pytest.mark.parametrize(
    ("outcome", "price"),
    [(TradeOutcome.STOP, 94.0), (TradeOutcome.TIME_EXIT, 103.0)],
    ids=["gap_stop_open", "time_exit_close"],
)
def test_dividend_on_exit_date_counts_for_any_exit_type(outcome, price):
    plain = _one(outcome, price)
    with_div = _one(outcome, price, dividends=[DividendEvent(EXIT_DATE, 0.5)])
    assert with_div["dividends"] == pytest.approx(0.5)
    assert with_div["net_pnl"] == pytest.approx(plain["net_pnl"] + 0.5)


def test_stop_at_level_reference_case():
    got = _one(TradeOutcome.STOP, STOP)
    # exit_fill 96 * 0.999 = 95.904; net 95.904 - 100.1 = -4.196; /4 = -1.049
    assert got["exit_fill"] == pytest.approx(95.904)
    assert got["gross_r"] == pytest.approx(-1.0)
    assert got["net_pnl"] == pytest.approx(-4.196)
    assert got["net_r"] == pytest.approx(-1.049)


def test_gap_down_stop_at_open_reference_case():
    got = _one(TradeOutcome.STOP, 94.0)
    # gross 94 - 100 = -6, /4 = -1.5; net 94 * 0.999 - 100.1 = 93.906 - 100.1
    # = -6.194, /4 = -1.5485
    assert got["gross_pnl"] == pytest.approx(-6.0)
    assert got["gross_r"] == pytest.approx(-1.5)
    assert got["net_pnl"] == pytest.approx(-6.194)
    assert got["net_r"] == pytest.approx(-1.5485)


def test_time_exit_reference_case():
    got = _one(TradeOutcome.TIME_EXIT, 103.0)
    # exit_fill 103 * 0.999 = 102.897; net 102.897 - 100.1 = 2.797; /4 = 0.69925
    assert got["exit_fill"] == pytest.approx(102.897)
    assert got["gross_pnl"] == pytest.approx(3.0)
    assert got["net_pnl"] == pytest.approx(2.797)
    assert got["net_r"] == pytest.approx(0.69925)
    assert got["outcome"] == TradeOutcome.TIME_EXIT


def test_losing_time_exit_keeps_time_exit_outcome():
    got = _one(TradeOutcome.TIME_EXIT, 98.0)
    # net 98 * 0.999 - 100.1 = 97.902 - 100.1 = -2.198
    assert got["net_pnl"] == pytest.approx(-2.198)
    assert got["outcome"] == TradeOutcome.TIME_EXIT


def test_commission_five_bps_reference_case():
    model = ExecutionModel(version="test-c5", slippage_bps=10.0, commission_bps=5.0)
    got = _one(TradeOutcome.TARGET, TARGET, model=model)
    # 0.0005 * (100.1 + 107.892) = 0.0005 * 207.992 = 0.103996
    # net 7.792 - 0.103996 = 7.688004
    assert got["commission"] == pytest.approx(0.103996)
    assert got["net_pnl"] == pytest.approx(7.688004)
    assert got["model_version"] == "test-c5"


@pytest.mark.parametrize(
    ("outcome", "price"),
    [
        (TradeOutcome.TARGET, 108.0),
        (TradeOutcome.STOP, 94.0),
        (TradeOutcome.TIME_EXIT, 103.0),
    ],
)
def test_zero_cost_model_net_equals_gross_plus_dividends_exactly(outcome, price):
    model = ExecutionModel(version="zero", slippage_bps=0.0, commission_bps=0.0)
    got = _one(outcome, price, model=model, dividends=[DividendEvent(EXIT_DATE, 0.5)])
    # no costs: net = (price - 100) + 0.5 with no rounding difference
    assert got["net_pnl"] == got["gross_pnl"] + got["dividends"]
    assert got["net_pnl"] == (price - 100.0) + 0.5


def test_risk_is_the_pre_cost_entry_minus_stop():
    # R = 4 even though entry_fill - stop = 4.1: net_r = net_pnl / 4
    got = _one(TradeOutcome.TARGET, TARGET)
    assert got["net_r"] == pytest.approx(got["net_pnl"] / 4.0)


# --- non-closed passthrough ---------------------------------------------------------


def test_non_closed_signals_are_kept_with_nan_values():
    sim = _simulation(
        [
            (SimulationStatus.NOT_ENTERED, None, None, math.nan),
            _closed(TradeOutcome.TARGET, TARGET),
            (SimulationStatus.OPEN, None, None, math.nan),
            (SimulationStatus.UNRESOLVED, None, date(2024, 1, 3), math.nan),
        ]
    )
    entries = _entries(4)
    # a dividend inside the window for every signal
    events = [[DividendEvent(date(2024, 1, 2), 0.5)] for _ in range(4)]
    result = compute_trade_results(entries, sim, [ENTRY_DATE] * 4, events)
    assert list(result.status) == [
        SimulationStatus.NOT_ENTERED,
        SimulationStatus.CLOSED,
        SimulationStatus.OPEN,
        SimulationStatus.UNRESOLVED,
    ]
    assert list(result.outcome) == [None, TradeOutcome.TARGET, None, None]
    for name in VALUE_FIELDS:
        values = getattr(result, name)
        assert values.shape == (4,)
        assert np.isnan(values[[0, 2, 3]]).all(), name
    # closed: 7.792 + 0.5 = 8.292
    assert result.net_pnl[1] == pytest.approx(8.292)


def test_non_closed_signal_with_nan_entry_and_dates_does_not_raise():
    sim = _simulation([(SimulationStatus.NOT_ENTERED, None, None, math.nan)])
    entries = _entries(
        entry=math.nan, risk=math.nan, status=EntryStatus.GAP_THROUGH_STOP
    )
    result = compute_trade_results(entries, sim, [None], [[]])
    assert result.status[0] == SimulationStatus.NOT_ENTERED
    assert math.isnan(result.net_pnl[0])


def test_empty_inputs_return_empty_arrays():
    result = compute_trade_results(_entries(0), _simulation([]), [], [])
    for name in ("status", "outcome", *VALUE_FIELDS):
        assert getattr(result, name).shape == (0,)
    assert result.model_version == "exec-v1"


# --- validation ---------------------------------------------------------------------


def _valid_args(n=1):
    return (
        _entries(n),
        _simulation([_closed(TradeOutcome.TARGET, TARGET)] * n),
        [ENTRY_DATE] * n,
        [[] for _ in range(n)],
    )


@pytest.mark.parametrize(
    "which", [0, 1, 2, 3], ids=["entries", "simulation", "entry_date", "dividends"]
)
def test_mismatched_lengths_raise(which):
    args = list(_valid_args(2))
    args[which] = _valid_args(3)[which]
    with pytest.raises(ValueError, match="shape mismatch"):
        compute_trade_results(*args)


@pytest.mark.parametrize("bad", [math.nan, math.inf, 0.0, -1.0], ids=repr)
@pytest.mark.parametrize("field", ["entry", "risk", "exit_price"])
def test_closed_trade_with_bad_entry_risk_or_exit_raises(field, bad):
    entries = _entries(**({field: bad} if field != "exit_price" else {}))
    price = bad if field == "exit_price" else TARGET
    sim = _simulation([_closed(TradeOutcome.TARGET, price)])
    with pytest.raises(ValueError, match=field):
        compute_trade_results(entries, sim, [ENTRY_DATE], [[]])


def test_closed_trade_without_entry_date_raises():
    sim = _simulation([_closed(TradeOutcome.TARGET, TARGET)])
    with pytest.raises(TypeError, match="entry_date"):
        compute_trade_results(_entries(), sim, [None], [[]])


def test_duplicate_dividend_ex_date_raises():
    events = [
        DividendEvent(date(2024, 1, 2), 0.5),
        DividendEvent(date(2024, 1, 2), 0.5),
    ]
    with pytest.raises(ValueError, match="duplicate"):
        compute_trade_results(*_valid_args()[:3], [events])


def test_inputs_are_not_mutated():
    entries, sim, entry_date, _ = _valid_args(1)
    events = [[DividendEvent(date(2024, 1, 2), 0.5)]]
    before = (
        entries.entry.copy(),
        entries.risk.copy(),
        sim.exit_price.copy(),
        list(sim.status),
    )
    result = compute_trade_results(entries, sim, entry_date, events)
    result.status[0] = "changed"
    assert np.array_equal(entries.entry, before[0])
    assert np.array_equal(entries.risk, before[1])
    assert np.array_equal(sim.exit_price, before[2])
    assert list(sim.status) == before[3]
    assert entry_date == [ENTRY_DATE]
    assert events == [[DividendEvent(date(2024, 1, 2), 0.5)]]


# --- no look-ahead ------------------------------------------------------------------


def _weekdays(n):
    days, day = [], ENTRY_DATE
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return tuple(days)


def _panel(n_days, bars):
    grid = np.empty((4, 1, n_days))
    for k, value in enumerate((100.0, 101.0, 99.0, 100.0)):
        grid[k] = value
    for day, ohlc in bars.items():
        grid[:, 0, day] = ohlc
    return Panel(
        tickers=("T0",),
        dates=_weekdays(n_days),
        open=grid[0].copy(),
        high=grid[1].copy(),
        low=grid[2].copy(),
        close=grid[3].copy(),
        volume=np.ones((1, n_days)),
        quality=np.full((1, n_days), VALID, dtype=np.int8),
        mode=AdjustmentMode.SPLIT_ADJUSTED,
        snapshot_id="synthetic",
        snapshot_hash="synthetic",
    )


def _end_to_end(panel, events):
    entries = _entries()
    sim = simulate_trades(entries, np.array([0]), np.array([0]), panel)
    return compute_trade_results(entries, sim, [panel.dates[0]], [events])


def _values(result):
    return [float(getattr(result, name)[0]) for name in VALUE_FIELDS]


@pytest.mark.parametrize(
    "bars",
    [
        {3: (100.0, 108.0, 99.0, 107.0)},  # target on day 3
        {4: (94.0, 95.0, 93.0, 94.5)},  # gap-down stop on day 4
        {60: (102.0, 104.0, 101.0, 103.0)},  # time exit at close 103 (day 60)
    ],
    ids=["target", "gap_stop", "time_exit"],
)
def test_closed_result_unchanged_by_later_sessions_and_dividends(bars):
    inside = [DividendEvent(date(2024, 1, 2), 0.5)]
    short = _end_to_end(_panel(70, bars), inside)
    # appended sessions would hit the other level; extra ex-dates are after the
    # last possible exit (day 60 = 2024-03-25)
    later = [
        DividendEvent(date(2024, 3, 26), 1.0),
        DividendEvent(date(2024, 4, 15), 2.0),
    ]
    long = _end_to_end(
        _panel(80, {**bars, 72: (100.0, 120.0, 80.0, 100.0)}), inside + later
    )
    assert short.status[0] == SimulationStatus.CLOSED
    assert _values(short) == _values(long)
    assert short.outcome[0] == long.outcome[0]
