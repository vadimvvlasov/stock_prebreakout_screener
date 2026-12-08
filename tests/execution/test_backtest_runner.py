"""Tests for the backtest runner (task 52, #197), written for ``trades.parquet``.

Synthetic data (synthetic=True) from ``tests/state_panels.py``: NYSE sessions
2024-04-01 .. 07-26. AAA breaks out and is confirmed on Fri 2024-07-19 (week
15), with frozen resistance 104 and weekly ATR 2.5 (hand derivation in
``tests/filters/test_candidate_state_panel.py``). Bars: open = close,
high/low = close +- 1. Signal close (weekly close of week 15) = 108.

Default model exec-v1: slippage 10 bps, commission 0.

Scenario ENTERED: Mon 07-22 close/open 106, Tue 07-23 onward 101.
* entry = 106, stop = 104 - 1.0 * 2.5 = 101.5, risk = 4.5, target =
  106 + 2 * 4.5 = 115 (cap 3 * 2.5 = 7.5 >= 4.5, so entered);
* Tue 07-23: open 101 <= stop 101.5 -> stop at the open, exit_price 101;
* entry_fill = 106 * 1.001 = 106.106, exit_fill = 101 * 0.999 = 100.899;
* gross_pnl = 101 - 106 = -5, gross_r = -5 / 4.5;
* net_pnl = 100.899 - 106.106 = -5.207, net_r = -5.207 / 4.5;
* with a dividend of 1.0 ex 07-23 (entry < ex <= exit): net_pnl = -4.207.

Scenario SKIPPED (original breakout closes): Mon 07-22 open 100 <= stop 101.5
-> gap_through_stop, no trade.
Scenario OPEN: Mon 07-22 onward 106; the panel ends 07-26, before the horizon.
"""

from datetime import date

import numpy as np
import pyarrow.parquet as pq
import pytest

from screener.execution.backtest_runner import run_backtest
from screener.execution.corporate_events import CorporateEvent, EventKind
from screener.execution.dividends import DividendEvent
from screener.execution.trades_table import TRADES_SCHEMA
from tests.state_panels import (
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    breakout_closes,
    cut,
    day,
    flat_closes,
    panels,
)

SYNTHETIC = True
VOLUMES = {"AAA": {15: 10_000_000.0}, "CCC": {15: 10_000_000.0}}
IDS = {"snapshot_id": "snap-1", "parameter_set_id": "params-1", "rule_version": "r1"}


def closes_entered():
    c = breakout_closes()
    c[day(date(2024, 7, 22))] = 106.0
    c[day(date(2024, 7, 23)) :] = 101.0
    return c


def closes_open():
    c = breakout_closes()
    c[day(date(2024, 7, 22)) :] = 106.0
    return c


def run(tmp_path, closes, *, as_of=None, **kw):
    weekly, daily = panels(closes, as_of=as_of, volumes=VOLUMES)
    return run_with(tmp_path, weekly, daily, **kw)


def run_with(tmp_path, weekly, daily, **kw):
    path = run_backtest(
        weekly,
        daily,
        FakeWeekSource(weekly.tickers),
        tmp_path / "out",
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
        **(IDS | kw),
    )
    return path, {r["ticker"]: r for r in pq.read_table(path).to_pylist()}


def entered_closes():
    return {"AAA": closes_entered(), "BBB": flat_closes()}


def test_breakout_ticker_gives_one_row_with_hand_computed_values(tmp_path):
    path, rows = run(tmp_path, entered_closes())
    assert path == tmp_path / "out" / "trades.parquet"
    assert list(rows) == ["AAA"]  # BBB never confirms: no row
    r = rows["AAA"]
    assert (r["entry"], r["stop"], r["risk"], r["target"]) == (106.0, 101.5, 4.5, 115.0)
    assert r["exit_price"] == 101.0
    assert r["outcome"] == "stop"
    assert r["simulation_status"] == "closed"
    assert r["exit_date"] == date(2024, 7, 23)
    assert r["net_r"] == pytest.approx(-5.207 / 4.5)
    assert r["net_pnl"] == pytest.approx(-5.207)
    assert r["signal_close"] == pytest.approx(108.0)
    assert r["resistance"] == pytest.approx(104.0)
    assert r["weekly_atr"] == pytest.approx(2.5)


def test_signal_date_is_first_confirmation_even_when_panel_extends(tmp_path):
    _, rows = run(tmp_path, entered_closes())
    assert rows["AAA"]["signal_date"] == date(2024, 7, 19)


def test_entry_is_next_session_open_not_signal_close(tmp_path):
    _, rows = run(tmp_path, entered_closes())
    assert rows["AAA"]["entry_date"] == date(2024, 7, 22)
    assert rows["AAA"]["entry"] == 106.0  # not the 108 signal close


def test_signal_on_last_date_is_pending_with_null_levels(tmp_path):
    _, rows = run(tmp_path, entered_closes(), as_of=date(2024, 7, 19))
    r = rows["AAA"]
    assert r["entry_status"] == "pending"
    assert r["simulation_status"] is None
    assert r["entry_date"] is None
    for name in ("entry", "stop", "risk", "target", "net_r", "exit_price"):
        assert r[name] is None
    assert r["signal_close"] == pytest.approx(108.0)


def test_appending_the_entry_session_turns_pending_into_entered(tmp_path):
    _, rows = run(tmp_path, entered_closes(), as_of=date(2024, 7, 22))
    r = rows["AAA"]
    assert r["entry_status"] == "entered"
    assert r["simulation_status"] == "open"
    assert r["entry"] == 106.0


def test_skipped_signal_is_kept_with_status_and_null_results(tmp_path):
    _, rows = run(tmp_path, {"AAA": breakout_closes(), "BBB": flat_closes()})
    r = rows["AAA"]
    assert r["entry_status"] == "gap_through_stop"
    assert r["simulation_status"] == "not_entered"
    assert r["entry"] == pytest.approx(100.0)
    assert r["stop"] == pytest.approx(101.5)
    for name in ("risk", "target", "outcome", "exit_date", "net_r", "net_pnl"):
        assert r[name] is None


def test_open_trade_is_kept_with_null_results(tmp_path):
    _, rows = run(tmp_path, {"AAA": closes_open(), "BBB": flat_closes()})
    r = rows["AAA"]
    assert r["simulation_status"] == "open"
    assert r["entry_status"] == "entered"
    assert r["target"] == 115.0
    assert r["net_r"] is None
    assert r["outcome"] is None


def test_unresolved_trade_from_corporate_event_is_kept(tmp_path):
    event = CorporateEvent(EventKind.DELISTING, date(2024, 7, 24))
    _, rows = run(
        tmp_path,
        {"AAA": closes_open(), "BBB": flat_closes()},
        events={"AAA": [event]},
    )
    r = rows["AAA"]
    assert r["simulation_status"] == "unresolved"
    assert r["net_r"] is None


@pytest.mark.parametrize("name", list(IDS))
@pytest.mark.parametrize("bad", ["", "  ", None])
def test_empty_or_missing_id_raises(tmp_path, name, bad):
    weekly, daily = panels(entered_closes(), volumes=VOLUMES)
    with pytest.raises(ValueError, match=name):
        run_with(tmp_path, weekly, daily, **{name: bad})


def test_rows_carry_ids_and_execution_model_version(tmp_path):
    _, rows = run(tmp_path, entered_closes())
    r = rows["AAA"]
    assert (r["snapshot_id"], r["parameter_set_id"], r["rule_version"]) == (
        "snap-1",
        "params-1",
        "r1",
    )
    assert r["execution_model_version"] == "exec-v1"


def test_appended_sessions_after_exit_leave_closed_row_identical(tmp_path):
    closes = entered_closes()
    weekly, daily = panels(closes, volumes=VOLUMES)
    short_weekly, short = cut(daily, date(2024, 7, 24))
    _, full_rows = run_with(tmp_path / "a", weekly, daily)
    _, short_rows = run_with(tmp_path / "b", short_weekly, short)
    assert short_rows["AAA"] == full_rows["AAA"]
    assert short_rows["AAA"]["simulation_status"] == "closed"


def test_no_signal_writes_full_schema_with_zero_rows(tmp_path):
    path, rows = run(tmp_path, {"BBB": flat_closes()})
    table = pq.read_table(path)
    assert rows == {}
    assert table.num_rows == 0
    assert table.schema.equals(TRADES_SCHEMA)


def test_checked_flags_false_without_inputs_true_with_inputs(tmp_path):
    _, rows = run(tmp_path / "a", entered_closes())
    assert (rows["AAA"]["dividends_checked"], rows["AAA"]["events_checked"]) == (
        False,
        False,
    )
    _, rows = run(tmp_path / "b", entered_closes(), dividends={}, events={})
    assert (rows["AAA"]["dividends_checked"], rows["AAA"]["events_checked"]) == (
        True,
        True,
    )


def test_dividend_in_window_changes_only_that_row(tmp_path):
    closes = {"AAA": closes_entered(), "CCC": closes_entered()}
    dividend = DividendEvent(date(2024, 7, 23), 1.0)
    _, base = run(tmp_path / "a", closes)
    _, paid = run(tmp_path / "b", closes, dividends={"AAA": [dividend]})
    assert paid["AAA"]["dividends"] == 1.0
    assert paid["AAA"]["net_pnl"] == pytest.approx(-4.207)
    assert paid["CCC"] == base["CCC"] | {"dividends_checked": True}
    assert base["CCC"]["dividends"] == 0.0


def test_output_is_byte_identical_across_runs(tmp_path):
    a, _ = run(tmp_path / "a", entered_closes())
    b, _ = run(tmp_path / "b", entered_closes())
    assert a.read_bytes() == b.read_bytes()


def test_output_dir_created_and_inputs_not_mutated(tmp_path):
    weekly, daily = panels(entered_closes(), volumes=VOLUMES)
    before = (daily.open.copy(), daily.close.copy(), weekly.close.copy())
    path, _ = run_with(tmp_path / "deep" / "er", weekly, daily)
    assert path.parent == tmp_path / "deep" / "er" / "out"
    assert sorted(p.name for p in path.parent.iterdir()) == ["trades.parquet"]
    assert np.array_equal(daily.open, before[0])
    assert np.array_equal(daily.close, before[1])
    assert np.array_equal(weekly.close, before[2], equal_nan=True)


def test_weights_scale_the_reported_score_linearly(tmp_path):
    # Doubling every weight doubles every effective weight and every point
    # (no redistribution changes the ratio), so the score doubles exactly.
    from screener.features.score import DEFAULT_WEIGHTS

    _, base = run(tmp_path / "a", entered_closes())
    doubled = {g: 2 * w for g, w in DEFAULT_WEIGHTS.items()}
    _, twice = run(tmp_path / "b", entered_closes(), weights=doubled)
    assert base["AAA"]["score"] > 0
    assert twice["AAA"]["score"] == pytest.approx(2 * base["AAA"]["score"])
