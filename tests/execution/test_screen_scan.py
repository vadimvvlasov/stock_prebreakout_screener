"""Tests for the daily scanner command (task 57).

Synthetic data (synthetic=True), see ``screen_support``. Scenario, decision
date Mon 2024-07-22 (the panel's last session), frozen resistance 104 (the
fake snapshot of ``tests/state_panels.py``):

* AAA: the ``breakout_closes`` chart is confirmed on Fri 07-19 (week 15,
  hand derivation in ``tests/filters/test_candidate_state_panel.py``);
  confirmed state persists, close 100 on 07-22;
* WWW: flat 100, then 106 on 07-22: above 104 and week 16 is not complete,
  so ``breakout_watch``;
* PPP: flat 100, ``pre_breakout`` (100 <= 104);
* NNN: no chosen base window, so ``not_candidate``;
* SPY, XLK: benchmark ETFs, data only, never rows.

Score order: price position is (close - 80) / (105 - 80), 1.04 for WWW (above
the range) and 0.8 for AAA and PPP, so WWW scores higher and AAA / PPP tie,
ordered by ticker.
"""

import json
from datetime import date

import numpy as np
import pyarrow.parquet as pq
import pytest

from screener.data.weekly_resampler import resample_weekly
from screener.execution.candidate_rows import sort_rows
from screener.execution.candidates_table import CANDIDATES_SCHEMA
from screener.execution.screen_scan import ScreenError, scan_panel
from screener.execution.screen_wiring import default_engine
from screener.filters.candidate_state_panel import candidate_states_from_panel
from tests.execution.screen_support import (
    AS_OF,
    CAL,
    SPLIT,
    FakeClassification,
    fake_engine,
    freeze_panel,
    run_cli,
    services,
)
from tests.lookahead import assert_randomization_invariant, assert_truncation_invariant
from tests.state_panels import (
    RecordingCorrections,
    RecordingOutperformance,
    breakout_closes,
    day,
    flat_closes,
    panels,
)

SYNTHETIC = True
VOLUMES = {"AAA": {15: 10_000_000.0}}


def watch_closes():
    c = flat_closes()
    c[day(AS_OF)] = 106.0
    return c


def closes():
    return {
        "AAA": breakout_closes(),
        "NNN": flat_closes(),
        "PPP": flat_closes(),
        "SPY": flat_closes(),
        "WWW": watch_closes(),
        "XLK": flat_closes(),
    }


def daily_panel(data=None, as_of=AS_OF):
    _, daily = panels(data or closes(), as_of=as_of, volumes=VOLUMES)
    return daily


def snapshot(tmp_path, data=None, **kw):
    return freeze_panel(tmp_path, daily_panel(data), **kw)


def run(tmp_path, argv_extra=(), svc=None, data=None, **kw):
    root, snap_id = snapshot(tmp_path, data, **kw)
    out = tmp_path / "out"
    argv = [
        "run",
        "--snapshot",
        snap_id,
        "--snapshots-root",
        str(root),
        "--output-dir",
        str(out),
        *argv_extra,
    ]
    return run_cli(argv, svc or services()), out, root, snap_id


def table(out):
    return {
        r["ticker"]: r for r in pq.read_table(out / "candidates.parquet").to_pylist()
    }


def test_four_state_snapshot_prints_counts_and_candidate_lines(tmp_path, capsys):
    code, _, _, snap_id = run(tmp_path)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == (
        f"snapshot {snap_id} | as_of 2024-07-22 | pre_breakout 1 | "
        "breakout_watch 1 | confirmed_breakout 1 | evaluated 4 | "
        "classification_unavailable 0 | synthetic"
    )
    printed = [line.split()[:2] for line in lines[1:]]
    assert printed[0] == ["WWW", "breakout_watch"]  # highest score first
    assert sorted(printed[1:]) == [
        ["AAA", "confirmed_breakout"],
        ["PPP", "pre_breakout"],
    ]  # NNN (not_candidate) is not printed
    assert "close 106.00 resistance 104.00" in lines[1]


def test_candidates_file_has_one_row_per_evaluated_ticker_with_all_columns(tmp_path):
    _, out, _, _ = run(tmp_path)
    parquet = pq.read_table(out / "candidates.parquet")
    assert parquet.schema.equals(CANDIDATES_SCHEMA)
    ordered = parquet.to_pylist()
    assert ordered[0]["ticker"] == "WWW"
    assert ordered[-1]["ticker"] == "NNN"  # not_candidate rows come last
    candidates = ordered[:-1]
    assert candidates == sorted(
        candidates, key=lambda r: (-r["score_total"], r["ticker"])
    )
    rows = table(out)
    assert {t: r["state"] for t, r in rows.items()} == {
        "AAA": "confirmed_breakout",
        "WWW": "breakout_watch",
        "PPP": "pre_breakout",
        "NNN": "not_candidate",
    }
    ppp = rows["PPP"]
    assert ppp["close"] == 100.0
    assert ppp["close_date"] == AS_OF
    assert ppp["resistance"] == 104.0
    assert ppp["lowest_low"] == 80.0
    assert ppp["base_weeks"] == 10
    assert ppp["position"] == pytest.approx(0.8)  # (100 - 80) / (105 - 80)
    assert ppp["distance_to_resistance"] == pytest.approx(
        4 / 104
    )  # (resistance - close) / resistance, ADR-009
    # 20 sessions 06-24..07-22: 16 days of 1.0M shares and the 4 days of the
    # four-session week 13 (07-04) at 1.25M: 21M / 20 = 1.05M shares x $100
    assert ppp["dollar_volume_20d"] == pytest.approx(105_000_000.0)
    assert (ppp["sector"], ppp["industry"]) == ("Information Technology", "Software")
    assert (ppp["spy_etf_ticker"], ppp["sector_etf_ticker"]) == ("SPY", "XLK")
    assert ppp["industry_etf_ticker"] is None
    assert ppp["industry_etf_missing"] is True
    assert ppp["failed_check_ids"] == []
    assert ppp["mandatory_passed"] is True
    assert rows["AAA"]["score_total"] == pytest.approx(ppp["score_total"])
    assert rows["WWW"]["score_total"] > ppp["score_total"]
    nnn = rows["NNN"]
    assert nnn["mandatory_passed"] is False
    assert nnn["score_total"] is None and nnn["resistance"] is None
    assert "base_window" in nnn["failed_check_ids"]


def test_unknown_values_are_null_never_zero(tmp_path):
    data = {"AAA": flat_closes(), "SPY": flat_closes(), "XLK": flat_closes()}
    _, out, _, _ = run(tmp_path, svc=services(engine=default_engine), data=data)
    row = table(out)["AAA"]
    # 82 sessions are fewer than 126: the 6M return is unknown (null), not 0;
    # no industry ETF is mapped, name and exchange are not wired yet
    for name in ("name", "exchange", "spy_return_6m", "sector_return_12m"):
        assert row[name] is None
    assert row["industry_return_6m"] is None
    assert row["industry_rs_slope"] is None


def test_screen_json_has_provenance_and_no_clock(tmp_path):
    _, out, _, snap_id = run(tmp_path)
    data = json.loads((out / "screen.json").read_text())
    assert data["snapshot_id"] == snap_id
    assert data["as_of_date"] == data["data_through"] == "2024-07-22"
    assert data["rule_version"] == "rules-v1"
    assert data["data_kind"] == "synthetic"
    assert data["pit_labels"] == ["SURVIVORSHIP_BIASED", "GICS_HISTORICAL_UNAVAILABLE"]
    assert data["counts"] == {
        "pre_breakout": 1,
        "breakout_watch": 1,
        "confirmed_breakout": 1,
        "not_candidate": 1,
    }
    assert len(data["snapshot_hash"]) == 64


def test_market_provider_is_not_marked_synthetic(tmp_path, capsys):
    run(tmp_path, provider="yfinance")
    out = capsys.readouterr().out.splitlines()[0]
    assert not out.endswith("synthetic")


def test_states_and_scores_equal_the_engine_on_the_same_panels(tmp_path):
    _, out, _, _ = run(tmp_path)
    daily = daily_panel()
    weekly = resample_weekly(daily, CAL, daily.dates[-1])
    src = fake_engine(weekly, daily, None)
    expected = candidate_states_from_panel(
        weekly,
        daily,
        src.week_source,
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
    )
    rows = table(out)
    last = len(daily.dates) - 1
    for i, ticker in enumerate(expected.tickers):
        if ticker not in rows:
            continue
        state = expected.states.state[i, last]
        assert rows[ticker]["state"] == (
            "not_candidate" if state is None else state.value
        )
        total = expected.scores.total[i, last]
        if np.isnan(total):
            assert rows[ticker]["score_total"] is None
        else:
            assert rows[ticker]["score_total"] == total


def test_repeat_run_gives_byte_identical_files(tmp_path):
    root, snap_id = snapshot(tmp_path)
    first = tmp_path / "a"
    second = tmp_path / "b"
    for out in (first, second):
        code = run_cli(
            [
                "run",
                "--snapshot",
                snap_id,
                "--snapshots-root",
                str(root),
                "--output-dir",
                str(out),
            ],
            services(),
        )
        assert code == 0
    for name in ("candidates.parquet", "screen.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_nothing_is_written_outside_the_output_dir(tmp_path):
    _, out, _, _ = run(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["build", "out", "snapshots"]
    assert sorted(p.name for p in out.iterdir()) == [
        "candidates.parquet",
        "screen.json",
    ]


def test_missing_snapshot_exits_one_and_writes_nothing(tmp_path, capsys):
    code = run_cli(
        [
            "run",
            "--snapshot",
            "nope",
            "--snapshots-root",
            str(tmp_path / "s"),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        services(),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("error: snapshot nope not found")
    assert captured.out == ""
    assert not (tmp_path / "out").exists()


def test_tampered_snapshot_exits_one_and_writes_nothing(tmp_path, capsys):
    root, snap_id = snapshot(tmp_path)
    bars = root / snap_id / "bars" / SPLIT.value / "AAA.parquet"
    bars.write_bytes(bars.read_bytes() + b"x")
    code = run_cli(
        [
            "run",
            "--snapshot",
            snap_id,
            "--snapshots-root",
            str(root),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        services(),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("error: snapshot is not verified")
    assert not (tmp_path / "out").exists()


def test_snapshot_without_split_adjusted_mode_exits_one(tmp_path, capsys):
    from screener.domain.enums import AdjustmentMode

    code, out, _, _ = run(tmp_path, modes=(AdjustmentMode.RAW,))
    captured = capsys.readouterr()
    assert code == 1
    assert "mode 'split_adjusted'" in captured.err
    assert not out.exists()


@pytest.mark.parametrize("bad", ["../x", "a/b", ".."])
def test_snapshot_id_with_path_parts_is_refused(bad, tmp_path, capsys):
    code = run_cli(
        ["run", "--snapshot", bad, "--output-dir", str(tmp_path / "o")], services()
    )
    assert code == 1
    assert capsys.readouterr().err.startswith("error: invalid snapshot id")


def test_snapshot_with_only_benchmark_etfs_has_no_tickers(tmp_path, capsys):
    data = {"SPY": flat_closes()}
    code, out, _, _ = run(tmp_path, data=data)
    assert code == 1
    assert capsys.readouterr().err == "error: snapshot has no tickers\n"
    assert not out.exists()


def test_unavailable_classification_is_not_candidate_with_unknown_checks(
    tmp_path, capsys
):
    data = {"AAA": flat_closes(), "SPY": flat_closes()}
    svc = services(engine=default_engine, classification=FakeClassification(["AAA"]))
    code, out, _, _ = run(tmp_path, svc=svc, data=data)
    header = capsys.readouterr().out.splitlines()[0]
    assert code == 0
    assert "evaluated 1 | classification_unavailable 1" in header
    row = table(out)["AAA"]
    assert row["state"] == "not_candidate"
    assert "outperformance" in row["failed_check_ids"]
    assert "outperformance:" in row["reasons"]
    assert row["sector"] is None
    assert row["sector_etf_ticker"] is None
    assert row["industry_etf_missing"] is True


def test_missing_last_session_bar_is_not_candidate_without_stale_data(tmp_path):
    data = closes()
    data["PPP"] = flat_closes()
    data["PPP"][day(AS_OF)] = np.nan
    _, out, _, _ = run(tmp_path, data=data)
    row = table(out)["PPP"]
    assert row["state"] == "not_candidate"
    assert row["close"] is None
    assert row["score_total"] is None
    assert row["reasons"].startswith("no bar on 2024-07-22")


def test_too_little_history_is_not_candidate_not_an_error(tmp_path):
    data = {"AAA": flat_closes(), "SPY": flat_closes(), "XLK": flat_closes()}
    daily = daily_panel(data)
    short = make_short(daily, 25)  # 5 weeks
    svc = services(engine=default_engine)
    result = scan_panel(short, CAL, svc)
    row = result.rows[0]
    assert row["ticker"] == "AAA"
    assert row["state"] == "not_candidate"
    assert row["base_weeks"] is None


def make_short(daily, n):
    import dataclasses

    return dataclasses.replace(
        daily,
        dates=daily.dates[:n],
        **{
            f: getattr(daily, f)[:, :n]
            for f in ("open", "high", "low", "close", "volume")
        },
    )


def test_no_candidates_writes_zero_header_and_not_candidate_rows(tmp_path, capsys):
    data = {"NNN": flat_closes(), "SPY": flat_closes()}
    code, out, _, _ = run(tmp_path, data=data)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert len(lines) == 1
    assert (
        "pre_breakout 0 | breakout_watch 0 | confirmed_breakout 0 | evaluated 1"
        in lines[0]
    )
    assert table(out)["NNN"]["state"] == "not_candidate"


def test_screen_group_without_subcommand_prints_help(capsys):
    from screener.cli import main

    assert main(["screen"]) == 0
    out = capsys.readouterr().out
    assert "usage: screener screen" in out
    assert "run" in out


# --- no look-ahead ---------------------------------------------------------------


def scramble_tail(panel, t, rng):
    n = sum(1 for d in panel.dates if d <= t)
    arrays = {}
    for name in ("open", "high", "low", "close", "volume"):
        a = np.array(getattr(panel, name), dtype=float)
        a[:, n:] = rng.uniform(1.0, 200.0, size=a[:, n:].shape)
        arrays[name] = a
    import dataclasses

    return dataclasses.replace(panel, **arrays)


def truncate_panel(panel, t):
    n = sum(1 for d in panel.dates if d <= t)
    return make_short(panel, n)


def test_rows_of_the_decision_date_do_not_change_when_later_bars_are_appended():
    full = daily_panel(as_of=date(2024, 7, 26))
    t = date(2024, 7, 19)
    svc = services(engine=default_engine)

    def compute(panel):
        return list(scan_panel(panel, CAL, svc, as_of=t).rows)

    kw = {"extract": lambda out, _t: out}
    assert_truncation_invariant(compute, full, t, truncate=truncate_panel, **kw)
    assert_randomization_invariant(compute, full, t, scramble=scramble_tail, **kw)


def test_as_of_that_is_not_a_session_is_refused():
    with pytest.raises(ScreenError, match="not a session"):
        scan_panel(daily_panel(), CAL, services(), as_of=date(2024, 7, 21))


def test_sort_rows_orders_candidates_by_score_then_ticker_and_others_last():
    rows = [
        {"ticker": "ZZZ", "state": "not_candidate", "score_total": None},
        {"ticker": "BBB", "state": "pre_breakout", "score_total": 50.0},
        {"ticker": "AAA", "state": "pre_breakout", "score_total": 50.0},
        {"ticker": "CCC", "state": "breakout_watch", "score_total": 60.0},
        {"ticker": "DDD", "state": "not_candidate", "score_total": None},
    ]
    assert [r["ticker"] for r in sort_rows(rows)] == ["CCC", "AAA", "BBB", "DDD", "ZZZ"]
