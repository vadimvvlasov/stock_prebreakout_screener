import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from screener.calendars.nyse import NyseCalendar
from screener.cli import (
    build_parser,
    main,
    make_quality_report_registrar,
)
from screener.data.build_directory import (
    BuildInputs,
    BuildMetadata,
    build_directory,
)
from screener.data.corporate_actions import CorporateActionsStore
from screener.domain.enums import AdjustmentMode

# Synthetic data (synthetic=True): tiny hand-made bars, not from any provider.
# Window sessions: Tue 2024-01-02 .. Fri 2024-01-05 (4 sessions).
CAL = NyseCalendar()
DAYS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
T1 = datetime(2024, 2, 1, tzinfo=UTC)
T2 = datetime(2024, 2, 2, tzinfo=UTC)
START, END = date(2024, 1, 2), date(2024, 1, 5)
WINDOW = ["--start", "2024-01-02", "--end", "2024-01-05"]


def make_bars(closes: list[float], days: list[str]) -> pd.DataFrame:
    rows = [(c, c + 1, c - 1, c, 1000.0) for c in closes]
    return pd.DataFrame(
        rows,
        index=pd.DatetimeIndex(days),
        columns=["Open", "High", "Low", "Close", "Volume"],
    )


def log_line(symbol: str, status: str, path: Path | None) -> str:
    return json.dumps(
        {
            "symbol": symbol,
            "status": status,
            "reason": None if status == "ok" else f"{symbol}: no data",
            "error": None if status == "ok" else "KeyError",
            "attempts": 1,
            "logged_at": "2024-01-10T00:00:00+00:00",
            "path": None if path is None else str(path),
        }
    )


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.raw = tmp / "raw"
        self.raw.mkdir()
        self.log = tmp / "fetch_log.jsonl"
        self.actions = tmp / "actions.parquet"
        self.output = tmp / "out" / "quality_report.json"
        self.lines: list[str] = []
        columns = CorporateActionsStore(tmp / "absent.parquet").read().columns
        pd.DataFrame({c: [] for c in columns}).to_parquet(self.actions)

    def add_ok(self, symbol: str, closes: list[float], days=DAYS) -> Path:
        path = self.raw / f"{symbol}.parquet"
        make_bars(closes, days).to_parquet(path)
        self.lines.append(log_line(symbol, "ok", path))
        return path

    def add_failed(self, symbol: str) -> None:
        self.lines.append(log_line(symbol, "failed", None))

    def flush(self, extra: list[str] | None = None) -> None:
        self.log.write_text("\n".join(self.lines + (extra or [])) + "\n")

    def flags(self) -> list[str]:
        return [
            *WINDOW,
            "--log-path", str(self.log),
            "--actions-path", str(self.actions),
            "--output", str(self.output),
        ]  # fmt: skip

    def standard(self) -> None:
        self.add_ok("CLEAN", [10, 11, 12, 13])
        self.add_ok("GAPPY", [10, 11, 13], DAYS[:2] + DAYS[3:])
        self.add_ok("JUMPY", [10, 11, 20, 21])  # +81.8% on 01-04, no split
        self.add_failed("FAILED")
        self.flush()


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def run(argv, capsys, clock=lambda: T1):
    def register(sub):
        data = sub.add_parser("data")
        commands = data.add_subparsers(dest="data_command")
        make_quality_report_registrar(CAL, clock)(commands)

    args = build_parser([register]).parse_args(["data", "quality-report", *argv])
    code = args.handler(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def test_end_to_end_report_content_and_exit(world, capsys):
    world.standard()
    code, out, err = run(world.flags(), capsys)
    assert code == 0 and err == ""
    assert out.strip() == str(world.output)
    report = load(world.output)
    by_symbol = {t["symbol"]: t for t in report["tickers"]}
    assert sorted(by_symbol) == ["CLEAN", "FAILED", "GAPPY", "JUMPY"]
    assert by_symbol["CLEAN"]["missing_sessions"] == 0
    assert by_symbol["CLEAN"]["present_sessions"] == 4
    assert by_symbol["GAPPY"]["missing_sessions"] == 1  # 2024-01-04 absent
    assert by_symbol["JUMPY"]["unresolved_jump_count"] == 1
    assert by_symbol["FAILED"]["fetch_status"] == "failed"
    assert [f["symbol"] for f in report["failed_tickers"]] == ["FAILED"]
    assert [(w["symbol"], w["day"]) for w in report["corporate_action_warnings"]] == [
        ("JUMPY", "2024-01-04")
    ]
    assert report["window"] == {"start": "2024-01-02", "end": "2024-01-05"}
    assert report["generated_at"] == T1.isoformat()


def test_corrupt_log_lines_are_counted(world, capsys):
    world.add_ok("CLEAN", [10, 11, 12, 13])
    world.flush(["not json", "{}"])
    code, _, _ = run(world.flags(), capsys)
    assert code == 0
    assert load(world.output)["summary"]["corrupt_log_lines"] == 2


def test_rerun_overwrites_with_new_generated_at(world, capsys):
    world.standard()
    run(world.flags(), capsys, clock=lambda: T1)
    run(world.flags(), capsys, clock=lambda: T2)
    assert load(world.output)["generated_at"] == T2.isoformat()
    assert [p.name for p in world.output.parent.iterdir()] == ["quality_report.json"]


def test_default_paths_come_from_data_dir(tmp_path, capsys):
    (tmp_path / "w").mkdir()
    actions_world = World(tmp_path / "w")
    data = tmp_path / "d"
    (data / "raw" / "yfinance").mkdir(parents=True)
    (data / "corporate_actions").mkdir()
    path = data / "raw" / "yfinance" / "CLEAN.parquet"
    make_bars([10, 11, 12, 13], DAYS).to_parquet(path)
    (data / "raw" / "yfinance" / "fetch_log.jsonl").write_text(
        log_line("CLEAN", "ok", path) + "\n"
    )
    shutil.copy(
        actions_world.actions, data / "corporate_actions" / "corporate_actions.parquet"
    )
    code, out, _ = run([*WINDOW, "--data-dir", str(data)], capsys)
    assert code == 0
    expected = data / "quality" / "quality_report.json"
    assert out.strip() == str(expected)
    assert expected.is_file()


def test_report_equals_build_directory_report(world, capsys):
    world.standard()
    code, _, _ = run(world.flags(), capsys)
    assert code == 0
    inputs = BuildInputs(
        fetch_log_path=world.log,
        actions_path=world.actions,
        output_dir=world.tmp / "build",
        modes=[AdjustmentMode.RAW],
        calendar=CAL,
        start=START,
        end=END,
        clock=lambda: T1,
        metadata=BuildMetadata("synthetic", "1.0", [], "u-1", "n-1"),
    )
    built = load(build_directory(inputs) / "quality_report.json")
    mine = load(world.output)
    for key in ("tickers", "summary", "corporate_action_warnings"):
        assert mine[key] == built[key]


def snapshot(tmp_path: Path) -> list[str]:
    return sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))


def assert_failed(world, capsys, fragment: str) -> None:
    before = snapshot(world.tmp)
    code, out, err = run(world.flags(), capsys)
    assert code == 1 and out == ""
    assert err.startswith("error: ") and fragment in err
    assert snapshot(world.tmp) == before
    assert not world.output.exists()


def test_missing_fetch_log_fails(world, capsys):
    assert_failed(world, capsys, "fetch log")


def test_missing_actions_store_fails(world, capsys):
    world.standard()
    world.actions.unlink()
    assert_failed(world, capsys, "corporate-actions store")


def test_log_without_ok_symbol_fails(world, capsys):
    world.add_failed("FAILED")
    world.flush()
    assert_failed(world, capsys, "no symbol with status ok")


def test_ok_line_without_path_names_symbol(world, capsys):
    world.lines.append(log_line("NOPATH", "ok", None))
    world.flush()
    assert_failed(world, capsys, "NOPATH")


def test_missing_raw_file_names_symbol(world, capsys):
    world.add_ok("GONE", [10, 11, 12, 13]).unlink()
    world.flush()
    assert_failed(world, capsys, "GONE")


def test_unreadable_raw_file_names_symbol(world, capsys):
    world.add_ok("BAD", [10, 11, 12, 13]).write_bytes(b"not parquet")
    world.flush()
    assert_failed(world, capsys, "BAD")


def test_malformed_raw_frame_names_symbol(world, capsys):
    path = world.add_ok("ODD", [10, 11, 12, 13])
    make_bars([10, 11, 12, 13], DAYS).drop(columns=["Volume"]).to_parquet(path)
    world.flush()
    assert_failed(world, capsys, "ODD")


def test_failure_keeps_existing_output_unchanged(world, capsys):
    world.output.parent.mkdir()
    world.output.write_text("old")
    world.add_ok("GONE", [10, 11, 12, 13]).unlink()
    world.flush()
    code, _, _ = run(world.flags(), capsys)
    assert code == 1
    assert world.output.read_text() == "old"


def test_keyboard_interrupt_exits_130_and_leaves_no_file(world, capsys, monkeypatch):
    world.standard()

    def interrupt(self, inputs):
        raise KeyboardInterrupt

    monkeypatch.setattr("screener.cli.QualityReportJob.run", interrupt)
    code, out, err = run(world.flags(), capsys)
    assert code == 130 and out == ""
    assert "interrupted" in err
    assert not world.output.parent.exists()


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--start", "2024-01-02"],
        ["--end", "2024-01-05"],
        ["--start", "2024/01/02", "--end", "2024-01-05"],
        ["--start", "20240102", "--end", "2024-01-05"],
        ["--start", "2024-01-02", "--end", "soon"],
        ["--start", "2024-01-06", "--end", "2024-01-05"],
    ],
)
def test_usage_errors_exit_2_and_write_nothing(world, argv):
    world.standard()
    before = snapshot(world.tmp)
    with pytest.raises(SystemExit) as exit_info:
        main(
            [
                "data", "quality-report", *argv,
                "--log-path", str(world.log),
                "--actions-path", str(world.actions),
                "--output", str(world.output),
            ]
        )  # fmt: skip
    assert exit_info.value.code == 2
    assert snapshot(world.tmp) == before


def test_registered_under_data_group_in_real_cli(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["data", "quality-report", "--help"])
    assert exit_info.value.code == 0
    assert "--start" in capsys.readouterr().out
