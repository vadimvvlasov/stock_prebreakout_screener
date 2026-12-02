import json
from datetime import UTC, date, datetime, timedelta, timezone

import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.data.bar_quality import BarQualityChecker, BarQualityResult
from screener.data.jump_check import JumpFinding
from screener.data.quality_report import (
    SCHEMA_VERSION,
    DuplicateSymbolError,
    FetchLogReader,
    NaiveClockError,
    QualityReportBuilder,
    TickerQuality,
    render,
    write,
)
from screener.domain.enums import BarQuality

# Synthetic data (synthetic=True): hand-made bars, not from any provider.
# Window 2024-01-02..2024-01-08: sessions Jan 2, 3, 4, 5, 8 (Jan 1 is a holiday,
# Jan 6-7 is a weekend), so 5 expected sessions.
START, END = date(2024, 1, 2), date(2024, 1, 8)
CALENDAR = NyseCalendar()
CHECKER = BarQualityChecker(CALENDAR)
NOW = datetime(2024, 1, 9, 12, 0, tzinfo=UTC)
TOP_KEYS = [
    "schema_version",
    "generated_at",
    "calendar",
    "window",
    "summary",
    "tickers",
    "failed_tickers",
    "corporate_action_warnings",
]
STATUS_KEYS = [s.value for s in BarQuality]


def bars(days, volume=100.0, overrides=None):
    index = pd.to_datetime(days)
    frame = pd.DataFrame(
        {"Open": 10.0, "High": 11.0, "Low": 9.0, "Close": 10.0, "Volume": volume},
        index=index,
    )
    for row, column, value in overrides or []:
        frame.loc[index[row], column] = value
    return frame


def ticker(symbol, frame, jumps=()):
    return TickerQuality(symbol, CHECKER.check(frame), jumps)


def log_line(symbol, status="ok", **extra):
    record = {
        "symbol": symbol,
        "status": status,
        "reason": None,
        "error": None,
        "attempts": 1,
        "logged_at": "2024-01-09T10:00:00+00:00",
        "path": None,
    }
    return json.dumps({**record, **extra})


def failed_line(symbol):
    return log_line(
        symbol,
        "failed",
        reason=f"{symbol}: boom",
        error="FetchError",
        attempts=3,
    )


def build(tickers=(), lines=(), requested=(), clock=lambda: NOW):
    return QualityReportBuilder(CALENDAR, clock).build(
        START, END, list(tickers), list(lines), requested
    )


def entry(report, symbol):
    return next(t for t in report["tickers"] if t["symbol"] == symbol)


FULL = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"]


def fixture_report():
    clean = ticker("CLEAN", bars(FULL))
    # Jan 4 missing (hand count: 1 missing session); Jan 5 bar has High < Low.
    gappy = ticker(
        "GAPPY",
        bars(
            ["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-08"],
            overrides=[(2, "High", 5.0)],
        ),
    )
    jump = JumpFinding(date(2024, 1, 3), date(2024, 1, 2), 0.5, False, None)
    jumpy = ticker("JUMPY", bars(FULL), [jump])
    lines = [
        log_line("CLEAN"),
        log_line("GAPPY"),
        log_line("JUMPY"),
        failed_line("FAILED"),
    ]
    return build([jumpy, gappy, clean], lines, ["CLEAN", "NOFETCH"])


def test_report_top_level_keys_are_exact_and_ordered():
    report = fixture_report()
    assert list(report) == TOP_KEYS
    assert report["schema_version"] == SCHEMA_VERSION == 1


def test_generated_at_comes_from_injected_clock_in_utc():
    plus3 = timezone(timedelta(hours=3))
    clock = lambda: datetime(2024, 1, 9, 15, 0, tzinfo=plus3)
    assert build(clock=clock)["generated_at"] == "2024-01-09T12:00:00+00:00"


def test_naive_clock_raises():
    with pytest.raises(NaiveClockError):
        build(clock=lambda: datetime(2024, 1, 9))


def test_calendar_and_window_are_reported():
    report = fixture_report()
    assert report["calendar"] == CALENDAR.source.as_dict()
    assert report["window"] == {"start": "2024-01-02", "end": "2024-01-08"}


def test_tickers_sorted_by_symbol_with_expected_fields():
    report = fixture_report()
    assert [t["symbol"] for t in report["tickers"]] == [
        "CLEAN",
        "FAILED",
        "GAPPY",
        "JUMPY",
        "NOFETCH",
    ]
    assert list(entry(report, "CLEAN")) == [
        "symbol",
        "fetch_status",
        "first_date",
        "last_date",
        "expected_sessions",
        "present_sessions",
        "missing_sessions",
        "unresolved_jump_count",
        "status_counts",
    ]


def test_clean_ticker_has_full_coverage():
    clean = entry(fixture_report(), "CLEAN")
    assert clean["first_date"] == "2024-01-02"
    assert clean["last_date"] == "2024-01-08"
    assert clean["expected_sessions"] == 5
    assert clean["present_sessions"] == 5
    assert clean["missing_sessions"] == 0
    assert clean["fetch_status"] == "ok"


def test_ticker_with_missing_session_and_invalid_bar_counts():
    gappy = entry(fixture_report(), "GAPPY")
    assert gappy["present_sessions"] == 4
    assert gappy["missing_sessions"] == 1


def test_status_counts_of_gappy_ticker_by_status():
    counts = entry(fixture_report(), "GAPPY")["status_counts"]
    # 4 bars: 3 valid + 1 invalid (High < Low); 1 missing session (Jan 4).
    assert counts["valid"] == 3
    assert counts["invalid"] == 1
    assert counts["missing"] == 1


def test_status_counts_has_every_status_in_enum_order():
    for t in fixture_report()["tickers"]:
        assert list(t["status_counts"]) == STATUS_KEYS
    assert list(fixture_report()["summary"]["status_counts"]) == STATUS_KEYS


def test_missing_status_count_equals_missing_sessions():
    for t in fixture_report()["tickers"]:
        assert t["status_counts"]["missing"] == t["missing_sessions"]


def test_summary_totals():
    summary = fixture_report()["summary"]
    # Tickers: CLEAN, FAILED, GAPPY, JUMPY, NOFETCH. ok: CLEAN, GAPPY, JUMPY.
    assert summary["total_tickers"] == 5
    assert summary["ok_tickers"] == 3
    assert summary["failed_tickers"] == 1
    assert summary["not_fetched_tickers"] == 1
    assert summary["corrupt_log_lines"] == 0
    # valid: 5 (CLEAN) + 3 (GAPPY) + 5 (JUMPY) = 13; invalid 1; missing 1.
    assert summary["status_counts"]["valid"] == 13
    assert summary["status_counts"]["invalid"] == 1
    assert summary["status_counts"]["missing"] == 1


def test_failed_ticker_without_bars_appears_in_tickers():
    failed = entry(fixture_report(), "FAILED")
    assert failed["fetch_status"] == "failed"
    assert failed["first_date"] is None
    assert failed["last_date"] is None
    assert failed["present_sessions"] == 0
    assert failed["expected_sessions"] == 5


def test_failed_tickers_lists_fetch_details_sorted():
    lines = [failed_line("ZZZ"), failed_line("AAA"), log_line("MID")]
    report = build([], lines)
    assert report["failed_tickers"] == [
        {
            "symbol": s,
            "reason": f"{s}: boom",
            "error": "FetchError",
            "attempts": 3,
            "logged_at": "2024-01-09T10:00:00+00:00",
        }
        for s in ["AAA", "ZZZ"]
    ]


def test_latest_line_wins_failed_then_ok_is_ok():
    report = build([], [failed_line("X"), log_line("X")])
    assert entry(report, "X")["fetch_status"] == "ok"
    assert report["failed_tickers"] == []


def test_latest_line_wins_ok_then_failed_is_failed():
    report = build([], [log_line("X"), failed_line("X")])
    assert entry(report, "X")["fetch_status"] == "failed"
    assert [f["symbol"] for f in report["failed_tickers"]] == ["X"]


def test_requested_symbol_absent_from_log_is_not_fetched():
    nofetch = entry(fixture_report(), "NOFETCH")
    assert nofetch["fetch_status"] == "not_fetched"
    assert nofetch["present_sessions"] == 0


def test_symbol_with_bars_but_no_log_line_is_not_fetched():
    report = build([ticker("BARS", bars(FULL))], [])
    assert entry(report, "BARS")["fetch_status"] == "not_fetched"


@pytest.mark.parametrize(
    "line",
    [
        "{not json",
        "[1, 2]",
        '"text"',
        json.dumps({"status": "ok"}),
        json.dumps({"symbol": 5, "status": "ok"}),
        json.dumps({"symbol": "X", "status": "pending"}),
        json.dumps({"symbol": "X"}),
    ],
)
def test_corrupt_log_lines_are_skipped_and_counted(line):
    report = build([], [line, log_line("GOOD")])
    assert report["summary"]["corrupt_log_lines"] == 1
    assert [t["symbol"] for t in report["tickers"]] == ["GOOD"]


def test_unknown_status_is_not_treated_as_ok():
    report = build([], [log_line("X", status="success")], ["X"])
    assert entry(report, "X")["fetch_status"] == "not_fetched"
    assert report["summary"]["corrupt_log_lines"] == 1


def test_blank_log_lines_are_ignored():
    report = build([], ["", "  ", log_line("X")])
    assert report["summary"]["corrupt_log_lines"] == 0


def test_corrupt_line_does_not_replace_earlier_valid_line():
    report = build([], [log_line("X"), "{broken"])
    assert entry(report, "X")["fetch_status"] == "ok"


def test_warnings_list_only_unexplained_jumps_sorted():
    jumps_b = [
        JumpFinding(date(2024, 1, 5), date(2024, 1, 4), -0.4, False, None),
        JumpFinding(date(2024, 1, 3), date(2024, 1, 2), 0.5, False, None),
        JumpFinding(date(2024, 1, 4), date(2024, 1, 3), -0.5, True, 2.0),
    ]
    jumps_a = [JumpFinding(date(2024, 1, 8), date(2024, 1, 5), 0.3, False, None)]
    report = build(
        [ticker("B", bars(FULL), jumps_b), ticker("A", bars(FULL), jumps_a)],
        [log_line("A"), log_line("B")],
    )
    got = [(w["symbol"], w["day"]) for w in report["corporate_action_warnings"]]
    assert got == [("A", "2024-01-08"), ("B", "2024-01-03"), ("B", "2024-01-05")]
    assert report["corporate_action_warnings"][1] == {
        "symbol": "B",
        "day": "2024-01-03",
        "previous_day": "2024-01-02",
        "close_return": 0.5,
    }


def test_unresolved_jump_count_matches_warnings():
    report = fixture_report()
    assert entry(report, "JUMPY")["unresolved_jump_count"] == 1
    assert entry(report, "CLEAN")["unresolved_jump_count"] == 0
    assert len(report["corporate_action_warnings"]) == 1


def test_empty_universe_gives_valid_empty_report():
    report = build()
    assert report["tickers"] == []
    assert report["failed_tickers"] == []
    assert report["corporate_action_warnings"] == []
    assert report["summary"] == {
        "total_tickers": 0,
        "ok_tickers": 0,
        "failed_tickers": 0,
        "not_fetched_tickers": 0,
        "corrupt_log_lines": 0,
        "status_counts": dict.fromkeys(STATUS_KEYS, 0),
    }
    render(report)


def test_ticker_with_empty_bar_result_has_null_dates_and_zero_present():
    empty = ticker("EMPTY", bars([]))
    report = build([empty], [log_line("EMPTY")])
    got = entry(report, "EMPTY")
    assert got["first_date"] is None
    assert got["last_date"] is None
    assert got["present_sessions"] == 0
    assert got["fetch_status"] == "ok"


def test_bars_outside_window_do_not_count_as_present_but_keep_status():
    # Jan 9 is after the window; Jan 6 (Saturday) is off-calendar (invalid).
    days = ["2024-01-02", "2024-01-03", "2024-01-06", "2024-01-09"]
    got = entry(build([ticker("OUT", bars(days))], [log_line("OUT")]), "OUT")
    assert got["present_sessions"] == 2
    assert got["status_counts"]["valid"] == 3
    assert got["status_counts"]["invalid"] == 1
    assert got["last_date"] == "2024-01-09"


def test_duplicate_bars_on_one_session_count_once():
    frame = bars(["2024-01-02", "2024-01-02", "2024-01-03"])
    got = entry(build([ticker("DUP", frame)], []), "DUP")
    assert got["present_sessions"] == 2


def test_duplicate_symbol_in_ticker_inputs_raises():
    frame = bars(FULL)
    with pytest.raises(DuplicateSymbolError, match="'X'"):
        build([ticker("X", frame), ticker("X", frame)])


def test_duplicate_symbol_in_requested_raises():
    with pytest.raises(DuplicateSymbolError, match="'X'"):
        build([], [], ["X", "X"])


def test_requested_symbol_also_in_tickers_is_one_entry():
    report = build([ticker("X", bars(FULL))], [log_line("X")], ["X"])
    assert [t["symbol"] for t in report["tickers"]] == ["X"]


def test_nan_in_report_is_rejected_by_render():
    nan = JumpFinding(date(2024, 1, 3), date(2024, 1, 2), float("nan"), False, None)
    report = build([ticker("N", bars(FULL), [nan])], [log_line("N")])
    with pytest.raises(ValueError, match="Out of range float"):
        render(report)


def test_non_numeric_attempts_in_log_becomes_null():
    line = log_line("X", "failed", attempts="three")
    assert build([], [line])["failed_tickers"][0]["attempts"] is None


def test_json_is_byte_identical_across_runs(tmp_path):
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    write(fixture_report(), first)
    write(fixture_report(), second)
    assert first.read_bytes() == second.read_bytes()


def test_render_uses_indent_2_and_trailing_newline():
    text = render({"a": [1]})
    assert text == '{\n  "a": [\n    1\n  ]\n}\n'


def test_write_creates_parent_and_overwrites_existing_file(tmp_path):
    path = tmp_path / "deep" / "dir" / "quality_report.json"
    write({"a": 1}, path)
    write({"b": 2}, path)
    assert json.loads(path.read_text()) == {"b": 2}
    assert [p.name for p in path.parent.iterdir()] == ["quality_report.json"]


def test_write_failure_keeps_old_file_and_leaves_no_temp(tmp_path):
    path = tmp_path / "quality_report.json"
    write({"a": 1}, path)
    with pytest.raises(ValueError, match="Out of range float"):
        write({"a": float("nan")}, path)
    assert json.loads(path.read_text()) == {"a": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["quality_report.json"]


def test_fetch_log_reader_missing_file_has_no_lines(tmp_path):
    assert FetchLogReader(tmp_path / "none.jsonl").lines() == []


def test_fetch_log_reader_feeds_builder(tmp_path):
    path = tmp_path / "fetch.jsonl"
    path.write_text(failed_line("X") + "\n" + log_line("Y") + "\n{bad\n")
    report = build([], FetchLogReader(path).lines())
    assert [f["symbol"] for f in report["failed_tickers"]] == ["X"]
    assert report["summary"]["corrupt_log_lines"] == 1


def test_builder_accepts_precomputed_result_without_bar_frame():
    result = BarQualityResult(
        pd.Series([BarQuality.VALID], index=pd.to_datetime(["2024-01-02"])),
        pd.Series([()], index=pd.to_datetime(["2024-01-02"])),
        (),
    )
    report = build([TickerQuality("P", result)], [log_line("P")])
    assert entry(report, "P")["present_sessions"] == 1
