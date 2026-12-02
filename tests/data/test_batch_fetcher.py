import ast
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from screener.data.batch_fetcher import (
    BatchConfig,
    RateLimitStreakError,
    fetch_batch,
)
from screener.data.yfinance_adapter import (
    EmptyResultError,
    FetchError,
    InvalidSymbolError,
    MalformedResultError,
    RateLimitError,
    SnapshotExistsError,
)

MOMENT = datetime(2026, 12, 2, 14, 30, 5, tzinfo=UTC)
SRC = Path(__file__).parent.parent.parent / "src" / "screener"


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class ScriptedFetcher:
    """Per symbol a list of outcomes: a Path (success) or an exception (raised)."""

    def __init__(self, script: dict[str, list[Path | BaseException]]) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[str] = []

    def __call__(self, symbol: str) -> Path:
        self.calls.append(symbol)
        outcome = self.script[symbol].pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def clock() -> datetime:
    return MOMENT


def ok_path(symbol: str) -> Path:
    return Path(f"data/{symbol}.parquet")


def good(*symbols: str) -> dict[str, list[Path | BaseException]]:
    return {s: [ok_path(s)] for s in symbols}


def rate(symbol: str) -> RateLimitError:
    return RateLimitError(symbol)


def read_log(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()]


def run(symbols, script, tmp_path, sleep=None, **config):
    sleep = sleep or FakeSleep()
    fetcher = ScriptedFetcher(script)
    log = tmp_path / "logs" / "fetch_log.jsonl"
    result = fetch_batch(symbols, fetcher, log, sleep, clock, BatchConfig(**config))
    return result, fetcher, sleep, log


def test_config_defaults_match_spec():
    config = BatchConfig()
    assert (
        config.max_attempts,
        config.backoff_base_seconds,
        config.pause_seconds,
        config.rate_limit_streak,
    ) == (3, 2.0, 2.0, 3)


def test_symbols_processed_in_given_order_and_duplicates_once(tmp_path):
    result, fetcher, _, log = run(
        ["B", "A", "B", "C", "A"], good("A", "B", "C"), tmp_path
    )
    assert fetcher.calls == ["B", "A", "C"]
    assert [r["symbol"] for r in read_log(log)] == ["B", "A", "C"]
    assert result.ok == 3


def test_empty_list_returns_zero_counts_and_creates_no_log(tmp_path):
    result, fetcher, sleep, log = run([], {}, tmp_path)
    assert (result.ok, result.failed, result.skipped, result.corrupt_log_lines) == (
        0,
        0,
        0,
        0,
    )
    assert fetcher.calls == [] and sleep.calls == []
    assert not log.exists() and not log.parent.exists()


@pytest.mark.parametrize(
    "error", [rate("A"), FetchError("A", ValueError("x")), RuntimeError("boom")]
)
def test_retryable_error_twice_then_success_logs_ok_with_backoff(tmp_path, error):
    # Retry 1 waits 2.0 * 2^0 = 2.0, retry 2 waits 2.0 * 2^1 = 4.0.
    script = {"A": [error, error, ok_path("A")]}
    result, _, sleep, log = run(["A"], script, tmp_path)
    (line,) = read_log(log)
    assert sleep.calls == [2.0, 4.0]
    assert (line["status"], line["attempts"], line["error"]) == ("ok", 3, None)
    assert line["reason"] is None
    assert line["path"] == str(ok_path("A"))
    assert result.ok == 1


@pytest.mark.parametrize(
    "error",
    [
        EmptyResultError("A"),
        InvalidSymbolError("A"),
        MalformedResultError("A", ["Close"]),
        SnapshotExistsError(Path("d")),
    ],
)
def test_non_retryable_error_one_attempt_no_sleep_logged_failed(tmp_path, error):
    result, fetcher, sleep, log = run(["A"], {"A": [error]}, tmp_path)
    (line,) = read_log(log)
    assert fetcher.calls == ["A"] and sleep.calls == []
    assert (line["status"], line["attempts"]) == ("failed", 1)
    assert line["error"] == type(error).__name__
    assert line["path"] is None
    assert result.failed == 1


def test_ticker_failing_every_attempt_logged_once_and_batch_continues(tmp_path):
    script = {"A": [FetchError("A", ValueError("x"))] * 3, "B": [ok_path("B")]}
    result, _fetcher, _, log = run(["A", "B"], script, tmp_path)
    lines = read_log(log)
    assert [(x["symbol"], x["status"], x["attempts"]) for x in lines] == [
        ("A", "failed", 3),
        ("B", "ok", 1),
    ]
    assert "A" in lines[0]["reason"]
    assert (result.ok, result.failed) == (1, 1)


def test_generic_exception_reason_names_symbol(tmp_path):
    script = {"A": [RuntimeError("boom")] * 3}
    _, _, _, log = run(["A"], script, tmp_path)
    (line,) = read_log(log)
    assert line["reason"] == "A: boom"
    assert line["error"] == "RuntimeError"


def test_keyboard_interrupt_propagates_and_log_has_completed_only(tmp_path):
    script = {"A": [ok_path("A")], "B": [KeyboardInterrupt()], "C": [ok_path("C")]}
    fetcher = ScriptedFetcher(script)
    log = tmp_path / "fetch_log.jsonl"
    with pytest.raises(KeyboardInterrupt):
        fetch_batch(["A", "B", "C"], fetcher, log, FakeSleep(), clock)
    assert [r["symbol"] for r in read_log(log)] == ["A"]
    assert fetcher.calls == ["A", "B"]


def test_pause_between_fetched_tickers_only(tmp_path):
    _, _, sleep, _ = run(["A", "B", "C"], good("A", "B", "C"), tmp_path)
    assert sleep.calls == [2.0, 2.0]


def test_pause_not_slept_for_single_ticker(tmp_path):
    _, _, sleep, _ = run(["A"], good("A"), tmp_path)
    assert sleep.calls == []


def test_pause_not_slept_before_or_around_skipped_ticker(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"symbol": "A", "status": "ok"}) + "\n")
    _, fetcher, sleep, _ = run(["A", "B", "C"], good("B", "C"), tmp_path)
    assert fetcher.calls == ["B", "C"]
    assert sleep.calls == [2.0]


def test_retry_waits_only_backoff_not_pause(tmp_path):
    script = {"A": [rate("A"), ok_path("A")], "B": [ok_path("B")]}
    _, _, sleep, _ = run(["A", "B"], script, tmp_path)
    # 2.0 backoff for A's retry, then one 2.0 pause between A and B.
    assert sleep.calls == [2.0, 2.0]
    script = {"A": [rate("A"), ok_path("A")]}
    _, _, sleep, _ = run(["A"], script, tmp_path / "x", pause_seconds=9.0)
    assert sleep.calls == [2.0]


def test_log_record_fields_and_utc_timestamp(tmp_path):
    _, _, _, log = run(["A"], good("A"), tmp_path)
    (line,) = read_log(log)
    assert list(line) == [
        "symbol",
        "status",
        "reason",
        "error",
        "attempts",
        "logged_at",
        "path",
    ]
    assert line["logged_at"] == "2026-12-02T14:30:05+00:00"


def test_log_is_append_only_and_parent_created(tmp_path):
    log = tmp_path / "deep" / "dir" / "fetch_log.jsonl"
    log.parent.mkdir(parents=True)
    old = json.dumps({"symbol": "Z", "status": "failed"}) + "\n"
    log.write_text(old)
    fetch_batch(["A"], ScriptedFetcher(good("A")), log, FakeSleep(), clock)
    assert log.read_text().startswith(old)
    assert len(read_log(log)) == 2


def test_log_missing_parent_directory_is_created(tmp_path):
    _, _, _, log = run(["A"], good("A"), tmp_path)
    assert log.parent.is_dir() and log.exists()


def test_cut_off_last_line_gets_newline_before_new_record(tmp_path):
    log = tmp_path / "fetch_log.jsonl"
    log.write_text('{"symbol": "Z", "sta')
    fetch_batch(["A"], ScriptedFetcher(good("A")), log, FakeSleep(), clock)
    lines = log.read_text().split("\n")
    assert lines[0] == '{"symbol": "Z", "sta'
    assert json.loads(lines[1])["symbol"] == "A"


def test_log_write_failure_is_raised(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(OSError):
        fetch_batch(
            ["A"], ScriptedFetcher(good("A")), blocker / "log.jsonl", FakeSleep(), clock
        )


def test_log_flushed_after_each_ticker(tmp_path):
    log = tmp_path / "fetch_log.jsonl"
    seen: list[int] = []

    def fetch(symbol: str) -> Path:
        seen.append(len(log.read_text().splitlines()) if log.exists() else 0)
        return ok_path(symbol)

    fetch_batch(["A", "B", "C"], fetch, log, FakeSleep(), clock)
    assert seen == [0, 1, 2]


def test_resume_skips_ok_refetches_failed_and_fetches_new(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    lines = [
        {"symbol": "A", "status": "ok"},
        {"symbol": "B", "status": "failed"},
        {"symbol": "C", "status": "failed"},
        {"symbol": "C", "status": "ok"},
    ]
    log.write_text("".join(json.dumps(x) + "\n" for x in lines))
    result, fetcher, _, _ = run(["A", "B", "C", "D"], good("B", "D"), tmp_path)
    assert fetcher.calls == ["B", "D"]
    assert (result.ok, result.failed, result.skipped) == (2, 0, 2)
    new = read_log(log)
    assert len(new) == 6 and new[1] == lines[1]


def test_resume_writes_nothing_under_data_root_for_skipped(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"symbol": "A", "status": "ok"}) + "\n")
    fetcher = ScriptedFetcher({})
    result = fetch_batch(["A"], fetcher, log, FakeSleep(), clock)
    assert result.skipped == 1 and fetcher.calls == []
    assert list(root.iterdir()) == []


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        "[1, 2]",
        '{"status": "ok"}',
        '{"symbol": "A"}',
        '{"symbol": "A", "status": "done"}',
    ],
)
def test_corrupt_line_skipped_counted_warned_and_ticker_refetched(
    tmp_path, caplog, bad
):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text(bad + "\n")
    with caplog.at_level(logging.WARNING):
        result, fetcher, _, _ = run(["A"], good("A"), tmp_path)
    assert result.corrupt_log_lines == 1
    assert fetcher.calls == ["A"]
    assert log.read_text().startswith(bad + "\n")
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_corrupt_only_run_does_not_modify_file(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text("garbage\n")
    result = fetch_batch([], ScriptedFetcher({}), log, FakeSleep(), clock)
    assert log.read_text() == "garbage\n"
    assert result.corrupt_log_lines == 0  # empty input: nothing is read


def test_rate_limit_streak_stops_batch_with_error_and_counts(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"symbol": "S", "status": "ok"}) + "\n")
    script = {
        "O": [ok_path("O")],
        "R1": [rate("R1")] * 3,
        "R2": [rate("R2")] * 3,
        "R3": [rate("R3")] * 3,
    }
    fetcher = ScriptedFetcher(script)
    with pytest.raises(RateLimitStreakError) as info:
        fetch_batch(
            ["S", "O", "R1", "R2", "R3", "N1", "N2"], fetcher, log, FakeSleep(), clock
        )
    err = info.value
    assert (err.ok, err.failed, err.skipped) == (1, 3, 1)
    assert err.not_attempted == ["N1", "N2"]
    assert "N1" not in fetcher.calls
    lines = read_log(log)
    assert [(x["symbol"], x["status"], x["error"]) for x in lines[1:]] == [
        ("O", "ok", None),
        ("R1", "failed", "RateLimitError"),
        ("R2", "failed", "RateLimitError"),
        ("R3", "failed", "RateLimitError"),
    ]


def test_no_pause_after_stop(tmp_path):
    script = {"A": [rate("A")], "B": [rate("B")]}
    sleep = FakeSleep()
    fetcher = ScriptedFetcher(script)
    with pytest.raises(RateLimitStreakError):
        fetch_batch(
            ["A", "B", "C"],
            fetcher,
            tmp_path / "l.jsonl",
            sleep,
            clock,
            BatchConfig(max_attempts=1, rate_limit_streak=2),
        )
    assert sleep.calls == [2.0]


def test_streak_of_one_stops_on_first_rate_limited_ticker(tmp_path):
    with pytest.raises(RateLimitStreakError) as info:
        run(["A", "B"], {"A": [rate("A")] * 3}, tmp_path, rate_limit_streak=1)
    assert info.value.not_attempted == ["B"]


def test_ok_resets_streak(tmp_path):
    script = {
        "A": [rate("A")] * 3,
        "B": [rate("B")] * 3,
        "C": [ok_path("C")],
        "D": [rate("D")] * 3,
        "E": [rate("E")] * 3,
    }
    result, _, _, _ = run(list("ABCDE"), script, tmp_path)
    assert (result.ok, result.failed) == (1, 4)


def test_non_rate_limit_failure_resets_streak(tmp_path):
    script = {
        "A": [rate("A")] * 3,
        "B": [rate("B")] * 3,
        "C": [EmptyResultError("C")],
        "D": [rate("D")] * 3,
    }
    result, _, _, _ = run(list("ABCD"), script, tmp_path)
    assert result.failed == 4


def test_rate_limit_then_retry_success_counts_ok_and_resets_streak(tmp_path):
    script = {
        "A": [rate("A")] * 3,
        "B": [rate("B")] * 3,
        "C": [rate("C"), ok_path("C")],
        "D": [rate("D")] * 3,
    }
    result, _, _, _ = run(list("ABCD"), script, tmp_path)
    assert (result.ok, result.failed) == (1, 3)


def test_rate_limits_then_other_error_on_last_attempt_is_not_rate_limited(tmp_path):
    script = {
        "A": [rate("A"), rate("A"), FetchError("A", ValueError("x"))],
        "B": [rate("B")] * 3,
    }
    result, _, _, _ = run(["A", "B"], script, tmp_path, rate_limit_streak=2)
    assert result.failed == 2


def test_restart_after_stop_continues_with_unattempted_and_rate_limited(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    first = {"A": [ok_path("A")], "B": [rate("B")], "C": [rate("C")]}
    with pytest.raises(RateLimitStreakError):
        run(list("ABCD"), first, tmp_path, max_attempts=1, rate_limit_streak=2)
    result, fetcher, _, _ = run(list("ABCD"), good("B", "C", "D"), tmp_path)
    assert fetcher.calls == ["B", "C", "D"]
    assert (result.ok, result.skipped) == (3, 1)
    assert len(read_log(log)) == 6


def test_streak_counter_not_restored_from_log(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    rows = [{"symbol": s, "status": "failed", "error": "RateLimitError"} for s in "AB"]
    log.write_text("".join(json.dumps(x) + "\n" for x in rows))
    script = {"A": [rate("A")] * 3, "B": [rate("B")] * 3, "C": [ok_path("C")]}
    result, _, _, _ = run(list("ABC"), script, tmp_path, rate_limit_streak=3)
    assert (result.ok, result.failed) == (1, 2)


def test_result_counts_include_failed_and_skipped(tmp_path):
    log = tmp_path / "logs" / "fetch_log.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"symbol": "S", "status": "ok"}) + "\nbad\n")
    script = {"A": [ok_path("A")], "B": [EmptyResultError("B")]}
    result, _, _, _ = run(["S", "A", "B"], script, tmp_path)
    assert (result.ok, result.failed, result.skipped, result.corrupt_log_lines) == (
        1,
        1,
        1,
        1,
    )


def test_module_does_not_import_yfinance_or_call_time_directly():
    tree = ast.parse((SRC / "data" / "batch_fetcher.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any("yfinance" == m or m.startswith("yfinance.") for m in imported)
    assert "time" not in imported
