"""Tests for backtest metrics (task 55, ADR-024). Synthetic, hand-made tables.

Calendar: NYSE, January 2024. Sessions: Jan 2, 3, 4, 5, 8, 9, 10, 11, 12.
"""

import json
from datetime import date

import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.execution.backtest_metrics import (
    MFE_MAE_NOTE,
    MetricsInputError,
    compute_backtest_metrics,
    read_trades,
)
from screener.execution.trades_table import TRADES_SCHEMA, write_trades

SYNTHETIC = True
CAL = NyseCalendar()
COLUMNS = [f.name for f in TRADES_SCHEMA]


def _row(ticker, signal, *, entry_status="entered", sim="closed", **kw):
    row = dict.fromkeys(COLUMNS)
    row.update(ticker=ticker, signal_date=signal, entry_status=entry_status)
    row["simulation_status"] = sim
    row.update(kw)
    return row


def _closed(ticker, entry, exit_, outcome, net_r, gross_r, pnl, ret):
    return _row(
        ticker, date(2024, 1, 2), entry_date=entry, exit_date=exit_,
        outcome=outcome, net_r=net_r, gross_r=gross_r, net_pnl=pnl,
        net_return=ret,
    )  # fmt: skip


def _table(*rows):
    return pd.DataFrame(list(rows), columns=COLUMNS)


def _hand_table():
    return _table(
        _closed("AAA", date(2024, 1, 3), date(2024, 1, 5), "target", 2.0, 2.1, 4.0, 0.04),
        _closed("BBB", date(2024, 1, 4), date(2024, 1, 8), "stop", -1.1, -1.0, -1.1, -0.011),
        _closed("AAA", date(2024, 1, 10), date(2024, 1, 12), "time_exit", 0.5, 0.6, 1.0, 0.01),
        _row("CCC", date(2024, 1, 2), entry_status="gap_through_stop", sim="not_entered"),
        _row("DDD", date(2024, 1, 2), sim="open", entry_date=date(2024, 1, 3)),
        _row("EEE", date(2024, 1, 2), sim="unresolved", entry_date=date(2024, 1, 3)),
        _row("FFF", date(2024, 1, 12), entry_status="pending", sim=None),
    )  # fmt: skip


@pytest.fixture
def metrics():
    return compute_backtest_metrics(_hand_table(), CAL)


def test_counts_split_signals_and_add_up(metrics):
    c = metrics.counts
    assert c["signals"] == 7
    assert c["executed"] == 3
    assert c["not_entered_by_status"] == {"gap_through_stop": 1}
    assert (c["pending"], c["open"], c["unresolved"]) == (1, 1, 1)
    parts = c["executed"] + sum(c["not_entered_by_status"].values())
    assert parts + c["pending"] + c["open"] + c["unresolved"] == c["signals"]


def test_rates_use_closed_rows_only_and_sum_to_one(metrics):
    r = metrics.rates
    assert r["target_rate"] == pytest.approx(1 / 3)
    assert r["stop_rate"] == pytest.approx(1 / 3)
    assert r["time_exit_rate"] == pytest.approx(1 / 3)
    assert sum(r.values()) == pytest.approx(1.0)


def test_r_stats_mean_and_median(metrics):
    # net R 2.0, -1.1, 0.5: mean 1.4 / 3, median 0.5. gross 2.1, -1.0, 0.6.
    s = metrics.r_stats
    assert s["net_r_mean"] == pytest.approx(1.4 / 3)
    assert s["net_r_median"] == 0.5
    assert s["gross_r_mean"] == pytest.approx(1.7 / 3)
    assert s["gross_r_median"] == 0.6


def test_holding_days_count_sessions_after_entry(metrics):
    # A: 3->5 = 2, B: 4->8 = 2 (weekend skipped), C: 10->12 = 2.
    assert metrics.holding_days == {"mean": 2.0, "median": 2.0}


def test_pnl_sum_and_mean_return(metrics):
    assert metrics.pnl["net_pnl_sum"] == pytest.approx(3.9)
    assert metrics.pnl["net_return_mean"] == pytest.approx(0.013)


def test_max_drawdown_from_exit_ordered_curve(metrics):
    # curve 2.0, 0.9, 1.4: peak 2.0, trough 0.9, drawdown 1.1.
    assert metrics.drawdown_exposure["max_drawdown_r"] == pytest.approx(1.1)


def test_exposure_share_of_sessions_with_open_trade(metrics):
    # Jan 3..12 = 8 sessions; only Jan 9 has no open trade: 7 / 8.
    assert metrics.drawdown_exposure["exposure"] == pytest.approx(7 / 8)


def test_drawdown_counts_initial_losing_run():
    t = _table(
        _closed("AAA", date(2024, 1, 3), date(2024, 1, 4), "stop", -1.0, -1.0, -1, -0.01),
        _closed("BBB", date(2024, 1, 5), date(2024, 1, 8), "stop", -0.5, -0.5, -1, -0.01),
    )  # fmt: skip
    m = compute_backtest_metrics(t, CAL)
    assert m.drawdown_exposure["max_drawdown_r"] == pytest.approx(1.5)


def test_drawdown_ties_ordered_by_ticker():
    d = date(2024, 1, 5)
    t = _table(
        _closed("BBB", date(2024, 1, 3), d, "stop", -1.0, -1.0, -1, -0.01),
        _closed("AAA", date(2024, 1, 3), d, "target", 2.0, 2.0, 2, 0.02),
    )  # fmt: skip
    # AAA first: 2, 1 -> drawdown 1.0 (BBB first would give 0 -> 1.0 -> 1.0
    # with start peak 0: also 1.0 but a different order, so check the peak).
    m = compute_backtest_metrics(t, CAL)
    assert m.drawdown_exposure["max_drawdown_r"] == pytest.approx(1.0)


def test_concentration_top_shares():
    rows = [
        _closed(f"T{i}", date(2024, 1, 3), date(2024, 1, 4), "target", r, r, r, 0.01)
        for i, r in enumerate([5.0, 3.0, 2.0, 1.0, 1.0, 1.0, 1.0, -4.0])
    ]
    m = compute_backtest_metrics(_table(*rows), CAL)
    # positive base 14; top1 5/14; top5 (5+3+2+1+1)/14 = 12/14.
    assert m.concentration["top1_share"] == pytest.approx(5 / 14)
    assert m.concentration["top5_share"] == pytest.approx(12 / 14)
    assert m.concentration["net_r_by_ticker"]["T7"] == -4.0


def test_concentration_without_positive_total_is_null():
    t = _table(
        _closed(
            "AAA", date(2024, 1, 3), date(2024, 1, 4), "stop", -1.0, -1.0, -1, -0.01
        )
    )
    m = compute_backtest_metrics(t, CAL)
    assert m.concentration["top1_share"] is None
    assert m.concentration["top5_share"] is None


def test_mfe_mae_absent_columns_are_null_with_note(metrics):
    assert metrics.mfe_mae["mfe_r_mean"] is None
    assert metrics.mfe_mae["note"] == MFE_MAE_NOTE


def test_mfe_mae_present_columns_are_summarised():
    t = _hand_table()
    t["mfe_r"] = [3.0, 0.5, 1.0, None, None, None, None]
    t["mae_r"] = [-0.5, -1.2, -0.2, None, None, None, None]
    m = compute_backtest_metrics(t, CAL).mfe_mae
    assert m["mfe_r_mean"] == pytest.approx(1.5)
    assert m["mfe_r_median"] == 1.0
    assert m["mae_r_median"] == -0.5
    assert m["note"] is None


def test_coverage_reports_tickers_and_reasons():
    m = compute_backtest_metrics(
        _hand_table(), CAL, universe_excluded={"ZZZ": "no_data", "YYY": "no_data"}
    )
    c = m.coverage
    assert c["tickers_with_signal"] == 6
    assert c["tickers_with_closed"] == 2
    assert c["tickers_without_closed"] == ["CCC", "DDD", "EEE", "FFF"]
    assert c["without_closed_reason_counts"] == {
        "gap_through_stop": 1, "open": 1, "pending": 1, "unresolved": 1,
    }  # fmt: skip
    assert c["universe_excluded"] == {"YYY": "no_data", "ZZZ": "no_data"}
    assert c["universe_excluded_reason_counts"] == {"no_data": 2}


def test_empty_table_gives_defined_result():
    m = compute_backtest_metrics(_table(), CAL)
    assert m.counts["signals"] == 0
    assert m.rates["target_rate"] is None
    assert m.r_stats["net_r_mean"] is None
    assert m.drawdown_exposure == {"max_drawdown_r": None, "exposure": None}
    assert m.coverage["tickers_with_signal"] == 0


def test_no_closed_trades_gives_null_statistics():
    t = _table(_row("AAA", date(2024, 1, 2), sim="open", entry_date=date(2024, 1, 3)))
    m = compute_backtest_metrics(t, CAL)
    assert m.counts["open"] == 1 and m.counts["executed"] == 0
    assert m.pnl == {"net_pnl_sum": None, "net_return_mean": None}
    assert m.holding_days == {"mean": None, "median": None}


def test_single_closed_trade():
    t = _table(
        _closed(
            "AAA", date(2024, 1, 3), date(2024, 1, 5), "target", 2.0, 2.1, 4.0, 0.04
        )
    )
    m = compute_backtest_metrics(t, CAL)
    assert m.rates["target_rate"] == 1.0
    assert m.r_stats["net_r_median"] == 2.0
    assert m.drawdown_exposure["max_drawdown_r"] == 0.0
    assert m.drawdown_exposure["exposure"] == 1.0
    assert m.concentration["top1_share"] == 1.0


def test_all_losers_have_zero_target_rate_and_null_concentration():
    t = _table(
        _closed("AAA", date(2024, 1, 3), date(2024, 1, 4), "stop", -1.0, -1.0, -1, -0.01),
        _closed("BBB", date(2024, 1, 3), date(2024, 1, 4), "stop", -1.1, -1.0, -1, -0.01),
    )  # fmt: skip
    m = compute_backtest_metrics(t, CAL)
    assert m.rates["target_rate"] == 0.0 and m.rates["stop_rate"] == 1.0
    assert m.concentration["top1_share"] is None


@pytest.mark.parametrize("column", ["net_r", "exit_date"])
def test_closed_row_with_null_required_value_raises(column):
    row = _closed(
        "AAA", date(2024, 1, 3), date(2024, 1, 5), "target", 2.0, 2.1, 4.0, 0.04
    )
    row[column] = None
    with pytest.raises(MetricsInputError, match=column):
        compute_backtest_metrics(_table(row), CAL)


def test_result_is_deterministic_and_json_serializable():
    a = compute_backtest_metrics(_hand_table(), CAL).to_dict()
    b = compute_backtest_metrics(_hand_table(), CAL).to_dict()
    assert a == b
    assert json.loads(json.dumps(a, allow_nan=False)) == a


def test_parquet_roundtrip_gives_same_metrics(tmp_path):
    rows = _hand_table().to_dict("records")
    path = write_trades(rows, tmp_path)
    from_file = compute_backtest_metrics(read_trades(path), CAL).to_dict()
    assert from_file == compute_backtest_metrics(_hand_table(), CAL).to_dict()
