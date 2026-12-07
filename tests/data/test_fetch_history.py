"""Tests of the ``data fetch-history`` command and its wiring (#102)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from yfinance.exceptions import YFRateLimitError

from screener.cli import build_parser, make_fetch_history_registrar
from screener.data.fetch_history import UniqueSecondClock

NOW = datetime(2026, 12, 2, 14, 30, 5, tzinfo=UTC)


def synthetic_frame() -> pd.DataFrame:
    """Synthetic frame (synthetic=True): 2 valid daily bars."""
    index = pd.DatetimeIndex(
        ["2024-01-02", "2024-01-03"], tz="America/New_York", name="Date"
    )
    return pd.DataFrame(
        {
            "Open": [10.0, 11.0],
            "High": [11.0, 12.0],
            "Low": [9.0, 10.0],
            "Close": [10.5, 11.5],
            "Adj Close": [10.5, 11.5],
            "Volume": [100, 200],
            "Dividends": [0.0, 0.0],
            "Stock Splits": [0.0, 0.0],
        },
        index=index,
    )


class FakeFetch:
    def __init__(self, rate_limited=(), interrupt_on=None):
        self.calls: list[str] = []
        self.rate_limited = set(rate_limited)
        self.interrupt_on = interrupt_on

    def __call__(self, symbol, **kwargs):
        self.calls.append(symbol)
        if symbol == self.interrupt_on:
            raise KeyboardInterrupt
        if symbol in self.rate_limited:
            raise YFRateLimitError()
        return synthetic_frame()


class Env:
    def __init__(self, tmp_path, fetch):
        self.now = NOW
        self.tmp_path, self.fetch, self.sleeps = tmp_path, fetch, []

    def run(self, argv, capsys):
        registrar = make_fetch_history_registrar(
            self.fetch, self.sleeps.append, lambda: self.now
        )

        def register_data(subparsers):
            data = subparsers.add_parser("data")
            registrar(data.add_subparsers(dest="data_command"))

        args = build_parser([register_data]).parse_args(
            ["data", "fetch-history", *argv]
        )
        code = args.handler(args)
        return code, capsys.readouterr()

    @property
    def log(self) -> Path:
        return self.tmp_path / "data" / "raw" / "yfinance" / "fetch_log.jsonl"

    def data_args(self):
        return ["--data-dir", str(self.tmp_path / "data")]

    def symbols_file(self, text):
        path = self.tmp_path / "symbols.txt"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def log_records(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path, FakeFetch())


def test_symbols_file_ignores_blank_comment_lines_and_trims(env, capsys):
    path = env.symbols_file("# header\n\n  AAA \nBBB\n   \n#CCC\n")
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 0
    assert env.fetch.calls == ["AAA", "BBB"]
    assert out.out.strip() == "ok=2 failed=0 skipped=0 corrupt_log_lines=0"


def test_snapshot_input_fetches_only_include_rows_in_file_order(env, capsys):
    snapshot = env.tmp_path / "snap"
    snapshot.mkdir()
    pd.DataFrame(
        {
            "symbol": ["ZZZ", "EXC", "AAA", "REV"],
            "decision": ["include", "exclude", "include", "review"],
            "reason": ["", "", "", ""],
        }
    ).to_parquet(snapshot / "eligibility.parquet", index=False)
    code, _ = env.run(["--universe-snapshot", str(snapshot), *env.data_args()], capsys)
    assert code == 0
    assert env.fetch.calls == ["ZZZ", "AAA"]


@pytest.mark.parametrize(
    "argv", [[], ["--symbols-file", "a", "--universe-snapshot", "b"]]
)
def test_neither_or_both_inputs_exit_two(env, capsys, argv):
    with pytest.raises(SystemExit) as exit_info:
        env.run(argv, capsys)
    assert exit_info.value.code == 2


def test_empty_symbols_file_exits_one_and_creates_no_log(env, capsys):
    path = env.symbols_file("# only a comment\n\n")
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 1
    assert "no symbols" in out.err
    assert env.fetch.calls == []
    assert not env.log.exists()


def test_missing_symbols_file_exits_one_and_creates_no_log(env, capsys):
    path = str(env.tmp_path / "absent.txt")
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 1
    assert "absent.txt" in out.err
    assert not env.log.exists()


def test_snapshot_without_eligibility_file_exits_one(env, capsys):
    code, out = env.run(
        ["--universe-snapshot", str(env.tmp_path), *env.data_args()], capsys
    )
    assert code == 1
    assert "eligibility.parquet" in out.err
    assert not env.log.exists()


def test_snapshot_with_no_included_symbols_exits_one(env, capsys):
    pd.DataFrame({"symbol": ["A"], "decision": ["exclude"], "reason": [""]}).to_parquet(
        env.tmp_path / "eligibility.parquet", index=False
    )
    code, out = env.run(
        ["--universe-snapshot", str(env.tmp_path), *env.data_args()], capsys
    )
    assert code == 1
    assert "no symbols" in out.err


def test_same_second_symbols_both_end_ok_in_distinct_directories(env, capsys):
    path = env.symbols_file("AAA\nBBB\n")
    code, _ = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 0
    records = env.log_records()
    assert [r["status"] for r in records] == ["ok", "ok"]
    assert records[0]["path"] != records[1]["path"]
    assert Path(records[0]["path"]).exists() and Path(records[1]["path"]).exists()


def test_failed_ticker_exits_one_with_counts(env, capsys):
    env.fetch.rate_limited = {"BBB"}
    path = env.symbols_file("AAA\nBBB\nCCC\n")
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    # BBB is rate limited once in a row (streak 1 < 3): failed, batch goes on.
    assert code == 1
    assert out.out.strip() == "ok=2 failed=1 skipped=0 corrupt_log_lines=0"


def test_rate_limit_streak_exits_one_and_reports_not_attempted(env, capsys):
    env.fetch.rate_limited = {"A", "B", "C"}
    path = env.symbols_file("A\nB\nC\nD\nE\n")
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    # Streak of 3 stops the batch; D and E are never attempted.
    assert code == 1
    assert "rate limit" in out.err
    assert "ok=0 failed=3 skipped=0 corrupt_log_lines=0" in out.err
    assert "not attempted: 2" in out.err
    assert "rerun" in out.err
    assert "D" not in env.fetch.calls


def test_rerun_skips_ok_symbols_and_fetches_the_rest(env, capsys):
    path = env.symbols_file("AAA\nBBB\nCCC\n")
    env.fetch.interrupt_on = "CCC"
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 130
    assert [r["symbol"] for r in env.log_records()] == ["AAA", "BBB"]
    env.fetch.interrupt_on = None
    env.fetch.calls.clear()
    env.now = NOW + timedelta(hours=1)  # a later rerun, as in real use
    code, out = env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert code == 0
    assert env.fetch.calls == ["CCC"]
    assert out.out.strip() == "ok=1 failed=0 skipped=2 corrupt_log_lines=0"


def test_pause_between_symbols_uses_injected_sleep(env, capsys):
    path = env.symbols_file("AAA\nBBB\n")
    env.run(["--symbols-file", path, *env.data_args()], capsys)
    assert env.sleeps == [2.0]


def test_root_and_log_path_override_defaults(env, capsys):
    path = env.symbols_file("AAA\n")
    root, log = env.tmp_path / "r", env.tmp_path / "l" / "log.jsonl"
    code, _ = env.run(
        ["--symbols-file", path, "--root", str(root), "--log-path", str(log)], capsys
    )
    assert code == 0
    assert log.exists() and (root / log.parent.name).exists() is False
    assert any(root.glob("*/AAA.parquet"))


def test_unique_clock_moves_repeated_second_forward():
    clock = UniqueSecondClock(lambda: NOW)
    first, second, third = clock(), clock(), clock()
    # Fixed clock: each call is one second after the previous.
    assert [second - first, third - second] == [timedelta(seconds=1)] * 2


def test_unique_clock_follows_real_time_when_it_advances():
    times = iter([NOW, NOW + timedelta(seconds=10)])
    clock = UniqueSecondClock(lambda: next(times))
    assert clock() == NOW
    assert clock() == NOW + timedelta(seconds=10)
