"""Tests for the result breakdown (task 63, ADR-031).

Synthetic data (synthetic=True). SPY: NYSE sessions S[0..] from 2023-01-03,
close 100 everywhere except S[205] = 110, S[206] = 90 and S[207] = missing.

    signal a = S[205]: window S[6..205] has mean (199*100 + 110)/200 = 100.05,
                       close 110 above it            -> above_200d
    signal b = S[206]: mean (198*100 + 110 + 90)/200 = 100.0, close 90 below
                                                      -> below_200d
    signal u = S[198]: only 199 sessions of history  -> unknown
    signal m = S[207]: no close on the date          -> unknown

Ten rows (entry = signal date except row 2; exit dates are NYSE sessions):

    #  ticker signal exit        outcome    net R  status
    1  AAA    a      2023-12-28  target      2.0   closed
    2  AAA    b      2024-01-03  stop       -1.0   closed (entered 2023-12-29)
    3  BBB    a      2023-12-15  time_exit   0.5   closed
    4  BBB    u      2024-03-05  stop       -1.0   closed
    5  AAA    m      2024-03-12  target      2.0   closed
    6  BBB    a      2024-03-20  stop       -1.0   closed
    7-10  one open, unresolved, not_entered, pending row (not in breakdown)

Years (exit date; equity ordered by exit date, start peak 0):
    2023: rows 3, 1 -> 2 closed, target 50%, stop 0%, time-exit 50%, mean 1.25,
          median 1.25, equity 0.5, 2.5 -> max DD 0.
    2024: rows 2, 4, 5, 6 -> 4 closed, target 25%, stop 75%, mean -1/4 = -0.25,
          median of -1,-1,-1,2 = -1, equity -1,-2,0,-1 -> max DD 2.
Months: 2023-12 = year 2023 numbers; 2024-01: row 2 only (stop 100%, mean -1,
    DD 1); 2024-02: no row -> count 0 and null metrics; 2024-03: rows 4, 5, 6:
    target 1/3, stop 2/3, mean 0, median -1, equity -1, 1, 0 -> DD 1.
Regimes: above rows 3, 1, 6 (target, stop, time-exit 1/3 each, mean 0.5,
    median 0.5, equity 0.5, 2.5, 1.5 -> DD 1); below row 2 (1 closed, stop
    100%, mean -1, DD 1); unknown rows 4, 5 (target 50%, stop 50%, mean 0.5,
    median 0.5, equity -1, 1 -> DD 1).
Concentration: AAA = 2 - 1 + 2 = 3, BBB = 0.5 - 1 - 1 = -1.5; base = 3,
    top1 = 3/3 = 1, top5 = (3 - 1.5)/3 = 0.5; shares AAA 1.0, BBB -0.5.
"""

import json
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest

from screener.domain.enums import PitLabel
from screener.domain.oos_guard import OosHoldoutViolation
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, Fold, WalkForwardSplit
from screener.execution.backtest_metrics import MetricsInputError
from screener.execution.result_breakdown import (
    DESCRIPTIVE_NOTE,
    JSON_FILE,
    MARKDOWN_FILE,
    NOT_PIT_CLEAN,
    BreakdownInputError,
    Regime,
    build_result_breakdown,
    render_json,
    render_markdown,
    spy_regimes,
    write_breakdown,
)
from screener.execution.trades_table import TRADES_SCHEMA
from tests.lookahead import assert_no_lookahead
from tests.state_panels import CAL

SYNTHETIC = True
D = date
COLUMNS = [f.name for f in TRADES_SCHEMA]
LABELS = PitLabelSet([PitLabel.SURVIVORSHIP_BIASED])
CLEAN = PitLabelSet([PitLabel.PIT_COMPLETE])
S = CAL.sessions(D(2023, 1, 3), D(2024, 12, 31))
A, B, U, M = S[205], S[206], S[198], S[207]


def make_spy():
    close = pd.Series(100.0, index=pd.DatetimeIndex(S))
    close[pd.Timestamp(A)] = 110.0
    close[pd.Timestamp(B)] = 90.0
    return close.drop(pd.Timestamp(M))


class Reader:
    def __init__(self, series=None):
        self.series = make_spy() if series is None else series
        self.calls = []

    def __call__(self, rng):
        self.calls.append(rng)
        return self.series


def row(ticker, signal, status="closed", entry_status="entered", **kw):
    r = dict.fromkeys(COLUMNS)
    r.update(ticker=ticker, signal_date=signal, entry_status=entry_status)
    r["simulation_status"] = status
    r.update(kw)
    return r


def closed(ticker, signal, exit_, outcome, net_r, entry=None):
    return row(
        ticker, signal, entry_date=entry or signal, exit_date=exit_,
        outcome=outcome, net_r=net_r, gross_r=net_r, net_pnl=net_r,
        net_return=net_r,
    )  # fmt: skip


def make_table():
    return pd.DataFrame(
        [
            closed("AAA", A, D(2023, 12, 28), "target", 2.0),
            closed("AAA", B, D(2024, 1, 3), "stop", -1.0, entry=D(2023, 12, 29)),
            closed("BBB", A, D(2023, 12, 15), "time_exit", 0.5),
            closed("BBB", U, D(2024, 3, 5), "stop", -1.0),
            closed("AAA", M, D(2024, 3, 12), "target", 2.0),
            closed("BBB", A, D(2024, 3, 20), "stop", -1.0),
            row("AAA", A, status="open", entry_date=A),
            row("AAA", A, status="unresolved", entry_date=A),
            row("BBB", A, status="not_entered", entry_status="gap_through_stop"),
            row("BBB", A, status="pending", entry_status="pending"),
        ]
    )


def build(trades=None, reader=None, **kw):
    args = {
        "snapshot_id": "snap-1",
        "parameter_set_id": "params-1",
        "rule_version": "rules-1",
        "pit_labels": LABELS,
    }
    args.update(kw)
    trades = make_table() if trades is None else trades
    return build_result_breakdown(trades, CAL, reader or Reader(), **args)


def by_label(rows):
    return {r.label: r for r in rows}


# --- population -------------------------------------------------------------------


def test_only_closed_rows_enter_and_others_are_counted():
    res = build()
    assert res.closed_trades == 6
    n = res.not_in_breakdown
    assert (n.open, n.unresolved, n.not_entered, n.pending, n.signals) == (
        1, 1, 1, 1, 10,
    )  # fmt: skip
    assert sum(r.closed for r in res.years) == 6


# --- year and month ---------------------------------------------------------------


def test_year_rows_use_exit_date_with_hand_computed_numbers():
    years = by_label(build().years)
    assert list(years) == ["2023", "2024"]
    y23, y24 = years["2023"], years["2024"]
    assert (y23.closed, y23.target_rate, y23.stop_rate, y23.time_exit_rate) == (
        2, 0.5, 0.0, 0.5,
    )  # fmt: skip
    assert (y23.net_r_mean, y23.net_r_median, y23.max_drawdown_r) == (1.25, 1.25, 0.0)
    assert (y24.closed, y24.target_rate, y24.stop_rate) == (4, 0.25, 0.75)
    assert (y24.net_r_mean, y24.net_r_median, y24.max_drawdown_r) == (-0.25, -1.0, 2.0)


def test_trade_entered_in_december_and_exited_in_january_counts_in_january():
    res = build()
    months = by_label(res.months)
    assert months["2024-01"].closed == 1
    assert months["2023-12"].closed == 2  # the entry month holds the other two
    assert by_label(res.years)["2024"].closed == 4


def test_month_rows_with_hand_computed_numbers():
    months = by_label(build().months)
    jan, mar = months["2024-01"], months["2024-03"]
    assert (jan.closed, jan.stop_rate, jan.net_r_mean, jan.max_drawdown_r) == (
        1, 1.0, -1.0, 1.0,
    )  # fmt: skip
    assert mar.closed == 3
    assert mar.target_rate == pytest.approx(1 / 3)
    assert mar.stop_rate == pytest.approx(2 / 3)
    assert (mar.net_r_mean, mar.net_r_median, mar.max_drawdown_r) == (0.0, -1.0, 1.0)


def test_month_without_closed_trades_is_a_row_with_null_metrics():
    res = build()
    feb = by_label(res.months)["2024-02"]
    assert list(by_label(res.months)) == ["2023-12", "2024-01", "2024-02", "2024-03"]
    assert feb.closed == 0
    assert feb.net_r_mean is None and feb.target_rate is None
    assert feb.max_drawdown_r is None
    assert "| 2024-02 (insufficient) | 0 | n/a | n/a | n/a | n/a | n/a | n/a |" in (
        render_markdown(res)
    )


# --- insufficient sample ----------------------------------------------------------


def test_buckets_below_default_minimum_are_marked_insufficient_and_kept():
    res = build()
    assert res.min_closed_trades == 20
    assert all(r.insufficient for r in (*res.years, *res.months, *res.regimes))
    assert by_label(res.years)["2023"].net_r_mean == 1.25  # numbers still shown


def test_minimum_is_a_boundary_exactly_at_it_is_sufficient():
    res = build(min_closed_trades=2)
    months = by_label(res.months)
    assert not months["2023-12"].insufficient  # 2 closed, exactly the minimum
    assert months["2024-01"].insufficient  # 1 closed, one below
    assert not months["2024-03"].insufficient  # 3 closed, one above
    assert months["2024-02"].insufficient


# --- regime -----------------------------------------------------------------------


def test_regime_rows_with_hand_computed_numbers():
    reg = by_label(build().regimes)
    assert list(reg) == ["above_200d", "below_200d", "unknown"]
    above, below, unknown = reg["above_200d"], reg["below_200d"], reg["unknown"]
    assert above.closed == 3
    assert above.target_rate == pytest.approx(1 / 3)
    assert above.time_exit_rate == pytest.approx(1 / 3)
    assert (above.net_r_mean, above.net_r_median, above.max_drawdown_r) == (
        0.5, 0.5, 1.0,
    )  # fmt: skip
    assert (below.closed, below.stop_rate, below.net_r_mean) == (1, 1.0, -1.0)
    assert (unknown.closed, unknown.target_rate, unknown.net_r_mean) == (2, 0.5, 0.5)
    assert (unknown.net_r_median, unknown.max_drawdown_r) == (0.5, 1.0)


def test_regime_rows_all_present_even_when_a_regime_has_no_trade():
    only_above = make_table().iloc[[0, 2]]
    reg = by_label(build(only_above).regimes)
    assert reg["unknown"].closed == 0 and reg["unknown"].net_r_mean is None
    assert reg["below_200d"].closed == 0


def series_with_n_sessions(n, last=100.0):
    close = pd.Series(100.0, index=pd.DatetimeIndex(S[:n]))
    close.iloc[-1] = last
    return close


@pytest.mark.parametrize(
    ("n", "expected"),
    [(199, Regime.UNKNOWN), (200, Regime.ABOVE), (201, Regime.ABOVE)],
)
def test_regime_needs_200_sessions_of_history(n, expected):
    # last close 101 vs mean of the last 200 sessions = 100.005
    assert spy_regimes(series_with_n_sessions(n, 101.0), [S[n - 1]]) == {
        S[n - 1]: expected
    }


def test_close_exactly_equal_to_the_average_is_below():
    # all closes 100: the 200-session mean is exactly 100
    assert spy_regimes(series_with_n_sessions(200), [S[199]])[S[199]] == Regime.BELOW


def test_close_one_step_above_the_average_is_above():
    # mean = (199*100 + 100.5)/200 = 100.0025 < 100.5
    got = spy_regimes(series_with_n_sessions(200, 100.5), [S[199]])
    assert got[S[199]] == Regime.ABOVE


def test_missing_close_on_the_date_is_unknown():
    assert spy_regimes(make_spy(), [M])[M] == Regime.UNKNOWN


def test_gap_inside_the_window_is_unknown_not_filled():
    close = series_with_n_sessions(250, 101.0)
    close.iloc[100] = np.nan
    assert spy_regimes(close, [S[249]])[S[249]] == Regime.UNKNOWN


def test_regime_is_unchanged_when_later_spy_bars_are_appended():
    dates = list(S[:260])
    full = make_spy()

    def compute(series):
        return spy_regimes(
            series, [d for d in dates if pd.Timestamp(d) in series.index]
        )

    def truncate(series, t):
        return series[series.index <= pd.Timestamp(t)]

    def scramble(series, t, rng):
        out = series.copy()
        tail = out.index > pd.Timestamp(t)
        out[tail] = rng.uniform(1.0, 200.0, size=int(tail.sum()))
        return out

    assert_no_lookahead(
        compute, full, A,
        extract=lambda out, t: out[t], truncate=truncate, scramble=scramble,
    )  # fmt: skip
    assert_no_lookahead(
        compute, full, B,
        extract=lambda out, t: out[t], truncate=truncate, scramble=scramble,
    )  # fmt: skip


def test_breakdown_regime_does_not_change_with_later_spy_bars():
    cut = make_spy()
    cut = cut[cut.index <= pd.Timestamp(B)]
    short = by_label(build(reader=Reader(cut)).regimes)
    full = by_label(build().regimes)
    # signals a and b are decided identically; only m (no bar) stays unknown
    assert short["above_200d"] == full["above_200d"]
    assert short["below_200d"] == full["below_200d"]


# --- concentration ----------------------------------------------------------------


def test_concentration_shares_follow_adr_024():
    c = build().concentration
    assert (c.top1_share, c.top5_share) == (1.0, 0.5)
    assert [(t.ticker, t.net_r, t.share) for t in c.top_tickers] == [
        ("AAA", 3.0, 1.0),
        ("BBB", -1.5, -0.5),
    ]


def test_concentration_is_null_without_a_positive_ticker_total():
    losers = make_table().iloc[[1, 3]]
    c = build(losers).concentration
    assert (c.top1_share, c.top5_share) == (None, None)
    assert [t.share for t in c.top_tickers] == [None, None]


def test_concentration_lists_top_ten_ordered_with_ties_by_name():
    rows = [
        closed(f"T{i:02d}", A, D(2023, 12, 15), "target", 1.0 if i < 12 else 0.5)
        for i in range(15)
    ]
    c = build(pd.DataFrame(rows)).concentration
    names = [t.ticker for t in c.top_tickers]
    assert names == [f"T{i:02d}" for i in range(10)]  # 12 tied at 1.0, by name
    # base = 12*1.0 + 3*0.5 = 13.5
    assert c.top1_share == pytest.approx(1 / 13.5)
    assert c.top5_share == pytest.approx(5 / 13.5)
    assert c.top_tickers[0].share == pytest.approx(1 / 13.5)


def test_fewer_than_ten_tickers_lists_all_of_them():
    assert len(build().concentration.top_tickers) == 2


# --- report text ------------------------------------------------------------------


def test_header_has_ids_rule_version_span_and_pit_labels():
    text = render_markdown(build())
    head = text.split("## ")[0]
    for part in (
        "Snapshot id: snap-1", "Parameter set id: params-1", "Rule version: rules-1",
        "2023-12-15 to 2024-03-20", "PIT labels: SURVIVORSHIP_BIASED",
        "open 1, unresolved 1, not_entered 1, pending 1",
    ):  # fmt: skip
        assert part in head


def test_pit_labels_line_is_repeated_above_every_table():
    text = render_markdown(build())
    sections = text.split("\n## ")[1:]
    assert len(sections) == 4
    for sec in sections:
        lines = sec.splitlines()
        assert lines[2] == "PIT labels: SURVIVORSHIP_BIASED"
        assert lines[4].startswith("| ") or lines[4].startswith("Top 1")


def test_non_complete_label_adds_the_fixed_warning_sentence():
    assert NOT_PIT_CLEAN in render_markdown(build())


def test_pit_complete_adds_no_warning():
    text = render_markdown(build(pit_labels=CLEAN))
    assert NOT_PIT_CLEAN not in text
    assert "PIT labels: PIT_COMPLETE" in text


def test_report_states_splits_are_descriptive():
    assert DESCRIPTIVE_NOTE in render_markdown(build())


def test_report_has_no_mfe_mae_columns_when_the_table_lacks_them():
    assert "MFE" not in render_markdown(build())


def test_report_shows_mfe_mae_when_the_table_has_them():
    table = make_table()
    table["mfe_r"] = 3.0
    table["mae_r"] = -0.5
    res = build(table)
    assert by_label(res.years)["2023"].mfe_r_mean == 3.0
    assert "Mean MFE R" in render_markdown(res)


# --- determinism ------------------------------------------------------------------


def test_same_inputs_give_identical_markdown_and_json():
    a, b = build(), build()
    assert render_markdown(a) == render_markdown(b)
    assert render_json(a) == render_json(b)


def test_json_has_sorted_keys_labels_and_no_nan():
    text = render_json(build())
    payload = json.loads(text)
    assert list(payload) == sorted(payload)
    assert payload["pit_labels"] == ["SURVIVORSHIP_BIASED"]
    assert payload["pit_clean"] is False
    assert "NaN" not in text
    assert payload["months"][2]["net_r_mean"] is None
    assert text.endswith("\n")


def test_write_breakdown_writes_both_files(tmp_path):
    res = build()
    md, js = write_breakdown(res, tmp_path / "out")
    assert md.name == MARKDOWN_FILE and js.name == JSON_FILE
    assert md.read_text(encoding="utf-8") == render_markdown(res)
    assert js.read_text(encoding="utf-8") == render_json(res)


# --- empty input ------------------------------------------------------------------


def test_empty_table_gives_header_and_no_closed_trades_text():
    res = build(pd.DataFrame())
    text = render_markdown(res)
    assert "No closed trades." in text
    assert "Snapshot id: snap-1" in text
    assert "| " not in text
    assert json.loads(render_json(res))["years"] == []


def test_table_without_closed_rows_counts_them_and_does_not_read_spy():
    reader = Reader()
    table = make_table().iloc[6:]
    res = build(table, reader=reader)
    assert res.closed_trades == 0
    assert (res.not_in_breakdown.open, res.not_in_breakdown.pending) == (1, 1)
    assert "No closed trades." in render_markdown(res)
    assert reader.calls == []


# --- input errors -----------------------------------------------------------------


@pytest.mark.parametrize("col", ["net_r", "exit_date", "entry_date", "outcome"])
def test_closed_row_with_null_field_raises_metrics_input_error(col):
    table = make_table()
    table.loc[0, col] = None
    with pytest.raises(MetricsInputError, match=col):
        build(table)


def test_missing_required_column_raises_naming_it():
    with pytest.raises(MetricsInputError, match="net_r"):
        build(make_table().drop(columns=["net_r"]))


@pytest.mark.parametrize("name", ["snapshot_id", "parameter_set_id", "rule_version"])
def test_blank_id_raises(name):
    with pytest.raises(BreakdownInputError, match=name):
        build(**{name: " "})


# --- OOS --------------------------------------------------------------------------

SPLIT = WalkForwardSplit(
    folds=(Fold(DateRange(D(2023, 1, 1), D(2023, 12, 31)),
                DateRange(D(2024, 1, 1), D(2024, 6, 30))),),
    oos=DateRange(D(2024, 7, 1), D(2024, 12, 31)),
)  # fmt: skip


class Sink:
    def __init__(self):
        self.records = []

    def __call__(self, record):
        self.records.append(record)


def clock():
    return datetime(2026, 1, 1, tzinfo=UTC)


def test_in_sample_trades_read_spy_once_over_the_in_sample_range():
    reader, sink = Reader(), Sink()
    res = build(reader=reader, split=SPLIT, audit_sink=sink, clock=clock)
    assert reader.calls == [DateRange(D(2023, 1, 1), D(2024, 6, 30))]
    assert sink.records == []
    assert res.data_range == DateRange(D(2023, 1, 1), D(2024, 6, 30))
    assert res.closed_trades == 6


@pytest.mark.parametrize("col", ["signal_date", "exit_date"])
def test_trade_date_inside_oos_raises_before_spy_is_read(col):
    reader, sink = Reader(), Sink()
    table = make_table()
    table.loc[0, col] = D(2024, 7, 2)
    with pytest.raises(OosHoldoutViolation):
        build(table, reader=reader, split=SPLIT, audit_sink=sink, clock=clock)
    assert reader.calls == []
    assert len(sink.records) == 1 and not sink.records[0].final_evaluation


def test_split_without_audit_sink_and_clock_raises():
    with pytest.raises(BreakdownInputError, match="audit_sink"):
        build(split=SPLIT)


def test_without_split_spy_is_read_with_history_before_first_signal():
    reader = Reader()
    build(reader=reader)
    rng = reader.calls[0]
    assert rng.end == M and rng.start == U - pd.Timedelta(days=400)
