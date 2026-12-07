import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from screener.cli import build_parser, make_ingest_corporate_actions_registrar
from screener.data.ingest_corporate_actions import (
    RawDirectoryError,
    ingest_directory,
    list_raw_files,
)

NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def clock():
    return NOW


def write_raw(directory: Path, symbol: str, rows, sidecar=True) -> Path:
    """rows: list of (date, dividend, split)."""
    directory.mkdir(parents=True, exist_ok=True)
    index = pd.DatetimeIndex([r[0] for r in rows], name="Date").tz_localize(
        "America/New_York"
    )
    frame = pd.DataFrame(
        {"Dividends": [r[1] for r in rows], "Stock Splits": [r[2] for r in rows]},
        index=index,
    )
    path = directory / f"{symbol}.parquet"
    frame.to_parquet(path, engine="pyarrow")
    if sidecar:
        Path(f"{path}.json").write_text(json.dumps({"symbol": symbol}))
    return path


def run(argv, capsys, clock=clock):
    parser = build_parser([lambda sub: _register_data_only(sub, clock)])
    args = parser.parse_args(["data", "ingest-corporate-actions", *argv])
    code = args.handler(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def _register_data_only(subparsers, clock):
    data = subparsers.add_parser("data")
    commands = data.add_subparsers(dest="data_command")
    make_ingest_corporate_actions_registrar(clock)(commands)


def store(tmp_path, *parts):
    return pd.read_parquet(tmp_path.joinpath(*parts))


STORE = ("corporate_actions", "corporate_actions.parquet")


def seed(tmp_path):
    raw = tmp_path / "raw" / "yfinance"
    write_raw(raw, "FWD", [("2024-01-02", 0.0, 2.0)])  # 2-for-1
    write_raw(raw, "REV", [("2024-01-02", 0.0, 0.1)])  # 1-for-10 reverse
    write_raw(raw, "DIV", [("2024-01-02", 0.5, 0.0)])
    return raw


def test_run_over_split_reverse_and_dividend_stores_sorted_rows(tmp_path, capsys):
    seed(tmp_path)
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    table = store(tmp_path, *STORE)
    assert (code, out.strip(), err) == (0, "ok=3 failed=0", "")
    assert list(table["instrument"]) == ["DIV", "FWD", "REV"]
    assert list(table["type"]) == ["dividend", "split", "split"]
    assert list(table["value"]) == [0.5, 2.0, 0.1]


def test_second_run_leaves_store_unchanged(tmp_path, capsys):
    seed(tmp_path)
    run(["--data-dir", str(tmp_path)], capsys)
    first = store(tmp_path, *STORE)
    code, out, _ = run(["--data-dir", str(tmp_path)], capsys)
    assert code == 0 and out.strip() == "ok=3 failed=0"
    pd.testing.assert_frame_equal(first, store(tmp_path, *STORE))


def test_bad_file_among_good_ones_fails_with_exit_one_and_stores_others(
    tmp_path, capsys
):
    raw = seed(tmp_path)
    write_raw(raw, "NOSIDE", [("2024-01-02", 0.0, 2.0)], sidecar=False)
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    assert code == 1
    assert out.strip() == "ok=3 failed=1"
    assert err.startswith("NOSIDE.parquet: ")
    assert list(store(tmp_path, *STORE)["instrument"]) == ["DIV", "FWD", "REV"]


def test_unreadable_parquet_is_reported_as_failed_symbol(tmp_path, capsys):
    raw = seed(tmp_path)
    (raw / "BAD.parquet").write_text("not parquet")
    (raw / "BAD.parquet.json").write_text(json.dumps({"symbol": "BAD"}))
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out.strip()) == (1, "ok=3 failed=1")
    assert err.startswith("BAD.parquet: ")


def test_conflicting_value_vs_store_fails_symbol_and_keeps_stored_row(tmp_path, capsys):
    raw = seed(tmp_path)
    run(["--data-dir", str(tmp_path)], capsys)
    write_raw(raw, "FWD", [("2024-01-02", 0.0, 3.0)])  # revised 2 -> 3
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out.strip()) == (1, "ok=2 failed=1")
    assert err.startswith("FWD.parquet: conflicting value")
    table = store(tmp_path, *STORE)
    assert table.loc[table["instrument"] == "FWD", "value"].tolist() == [2.0]


def test_missing_raw_dir_exits_one_without_store(tmp_path, capsys):
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out) == (1, "")
    assert "raw directory not found" in err
    assert not (tmp_path / "corporate_actions").exists()


def test_empty_raw_dir_prints_zero_counts_without_store(tmp_path, capsys):
    (tmp_path / "raw" / "yfinance").mkdir(parents=True)
    code, out, _ = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out.strip()) == (0, "ok=0 failed=0")
    assert not (tmp_path / "corporate_actions").exists()


def test_non_parquet_files_are_ignored(tmp_path, capsys):
    raw = seed(tmp_path)
    (raw / "fetch_log.jsonl").write_text("{}")
    (raw / ".X.parquet.tmp").write_text("x")
    (raw / "notes.txt").write_text("x")
    code, out, err = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out.strip(), err) == (0, "ok=3 failed=0", "")


def test_file_without_events_counts_ok_and_adds_nothing(tmp_path, capsys):
    raw = tmp_path / "raw" / "yfinance"
    write_raw(raw, "NONE", [("2024-01-02", 0.0, 0.0)])
    code, out, _ = run(["--data-dir", str(tmp_path)], capsys)
    assert (code, out.strip()) == (0, "ok=1 failed=0")
    assert len(store(tmp_path, *STORE)) == 0


def test_raw_dir_and_store_path_override_data_dir(tmp_path, capsys):
    raw = tmp_path / "myraw"
    write_raw(raw, "DIV", [("2024-01-02", 0.5, 0.0)])
    target = tmp_path / "out" / "s.parquet"
    code, out, _ = run(
        [
            "--data-dir",
            str(tmp_path / "x"),
            "--raw-dir",
            str(raw),
            "--store-path",
            str(target),
        ],
        capsys,
    )
    assert (code, out.strip()) == (0, "ok=1 failed=0")
    assert len(pd.read_parquet(target)) == 1


def test_interrupt_exits_130_with_message(tmp_path, capsys):
    seed(tmp_path)

    def interrupted_clock():
        raise KeyboardInterrupt

    code, _out, err = run(["--data-dir", str(tmp_path)], capsys, interrupted_clock)
    assert code == 130 and "interrupted" in err


def test_ingest_command_is_listed_in_data_help(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["data", "--help"])
    assert "ingest-corporate-actions" in capsys.readouterr().out


def test_list_raw_files_returns_sorted_top_level_parquet_only(tmp_path):
    for name in ("b.parquet", "a.parquet", "a.parquet.json", "c.txt"):
        (tmp_path / name).write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "z.parquet").write_text("x")
    assert [p.name for p in list_raw_files(tmp_path)] == ["a.parquet", "b.parquet"]


def test_list_raw_files_missing_dir_raises(tmp_path):
    with pytest.raises(RawDirectoryError):
        list_raw_files(tmp_path / "nope")


def test_ingest_directory_collects_failures_and_continues(tmp_path):
    for name in ("a", "b", "c"):
        (tmp_path / f"{name}.parquet").write_text("x")

    class Fake:
        def ingest(self, path):
            if path.name == "b.parquet":
                raise ValueError("boom")

    result = ingest_directory(tmp_path, Fake())
    assert result.ok == 2 and result.failed == 1
    assert (result.failures[0].file_name, result.failures[0].message) == (
        "b.parquet",
        "boom",
    )
