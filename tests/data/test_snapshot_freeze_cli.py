import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from screener.cli import build_parser, make_snapshot_freeze_registrar

# Synthetic data (synthetic=True): tiny hand-made build dir, not from any provider.
T0 = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
REPORT = {
    "calendar": {"name": "fake_cal", "version": "9.9", "calendar": "XNYS"},
    "tickers": [
        {
            "symbol": "AAA",
            "first_date": "2024-01-02",
            "last_date": "2024-01-08",
            "expected_sessions": 5,
            "present_sessions": 5,
        }
    ],
    "failed_tickers": [],
}
FLAGS = [
    "--provider-name", "yfinance",
    "--provider-version", "1.0",
    "--universe-snapshot-id", "u1",
    "--normalization-version", "n1",
    "--adjustment-mode", "split_adjusted",
    "--adjustment-mode", "raw",
]  # fmt: skip


def clock_at(moment=T0):
    return lambda: moment


def make_build(tmp_path, report=REPORT):
    build = tmp_path / "build"
    build.mkdir()
    (build / "bars.txt").write_bytes(b"synthetic")
    if report is not None:
        (build / "quality_report.json").write_text(json.dumps(report))
    return build


def run(argv, capsys, clock=None):
    def register(sub):
        data = sub.add_parser("data")
        commands = data.add_subparsers(dest="data_command")
        make_snapshot_freeze_registrar(clock or clock_at())(commands)

    args = build_parser([register]).parse_args(["data", "snapshot-freeze", *argv])
    code = args.handler(args)
    out = capsys.readouterr()
    return code, out.out, out.err


def snapshot_dirs(root):
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


def tree(path):
    return {p.name: p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_happy_path_prints_id_and_writes_manifest(tmp_path, capsys):
    build = make_build(tmp_path)
    before = tree(build)
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS,
                          "--source-url", "http://x/a?b=c=2024-01-01T00:00:00Z"],
                         capsys)  # fmt: skip
    root = tmp_path / "snapshots"
    snap_id = out.strip()
    assert (code, err, snapshot_dirs(root)) == (0, "", [snap_id])
    assert snap_id.startswith("20240102T030405Z") and "\n" not in out.strip()
    manifest = json.loads((root / snap_id / "manifest.json").read_text())
    assert manifest["provider"] == {"name": "yfinance", "version": "1.0"}
    assert manifest["universe_snapshot_id"] == "u1"
    assert manifest["normalization_version"] == "n1"
    assert manifest["adjustment_modes"] == ["split_adjusted", "raw"]
    assert manifest["source_urls"] == [
        {"url": "http://x/a?b=c", "retrieved_at": "2024-01-01T00:00:00Z"}
    ]
    assert manifest["calendar_source"] == REPORT["calendar"]
    assert tree(build) == before


def test_snapshots_root_overrides_data_dir(tmp_path, capsys):
    build = make_build(tmp_path)
    target = tmp_path / "elsewhere"
    code, out, _ = run(
        [str(build), "--data-dir", str(tmp_path), "--snapshots-root", str(target),
         *FLAGS], capsys)  # fmt: skip
    assert (code, snapshot_dirs(target)) == (0, [out.strip()])
    assert not (tmp_path / "snapshots").exists()


def test_default_data_dir_is_data(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    build = make_build(tmp_path)
    code, out, _ = run([str(build), *FLAGS], capsys)
    assert (code, snapshot_dirs(tmp_path / "data" / "snapshots")) == (0, [out.strip()])


def assert_failed(code, out, err, root):
    assert code == 1 and out == "" and err.startswith("error: ")
    assert snapshot_dirs(root) == []


def test_missing_build_dir_fails(tmp_path, capsys):
    code, out, err = run([str(tmp_path / "nope"), "--data-dir", str(tmp_path),
                          *FLAGS], capsys)  # fmt: skip
    assert_failed(code, out, err, tmp_path / "snapshots")


def test_empty_build_dir_fails(tmp_path, capsys):
    build = tmp_path / "empty"
    build.mkdir()
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS], capsys)
    assert_failed(code, out, err, tmp_path / "snapshots")


def test_symlink_in_build_dir_fails(tmp_path, capsys):
    build = make_build(tmp_path)
    (build / "link").symlink_to(build / "bars.txt")
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS], capsys)
    assert_failed(code, out, err, tmp_path / "snapshots")
    assert "symlink" in err


@pytest.mark.parametrize(
    "report",
    [None, {"tickers": [], "failed_tickers": []}, {**REPORT, "calendar": {"name": "x"}},
     {**REPORT, "calendar": "XNYS"}],
)  # fmt: skip
def test_bad_quality_report_fails(tmp_path, capsys, report):
    build = make_build(tmp_path, report)
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS], capsys)
    assert_failed(code, out, err, tmp_path / "snapshots")


def test_unreadable_quality_report_fails(tmp_path, capsys):
    build = make_build(tmp_path)
    (build / "quality_report.json").write_text("{not json")
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS], capsys)
    assert_failed(code, out, err, tmp_path / "snapshots")


def test_blank_required_flag_fails(tmp_path, capsys):
    build = make_build(tmp_path)
    flags = ["--provider-name", ""] + FLAGS[2:]
    code, out, err = run([str(build), "--data-dir", str(tmp_path), *flags], capsys)
    assert_failed(code, out, err, tmp_path / "snapshots")
    assert "provider_name" in err


@pytest.mark.parametrize(
    "extra",
    [["--adjustment-mode", "bogus"], ["--source-url", "no-equals"]],
)
def test_usage_errors_exit_two_and_create_nothing(tmp_path, capsys, extra):
    build = make_build(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        run([str(build), "--data-dir", str(tmp_path), *FLAGS, *extra], capsys)
    assert exit_info.value.code == 2
    assert snapshot_dirs(tmp_path / "snapshots") == []


def test_missing_required_flag_exits_two(tmp_path, capsys):
    build = make_build(tmp_path)
    with pytest.raises(SystemExit) as exit_info:
        run([str(build), "--data-dir", str(tmp_path)], capsys)
    assert exit_info.value.code == 2


def test_same_second_second_freeze_fails_and_keeps_snapshot(tmp_path, capsys):
    build = make_build(tmp_path)
    argv = [str(build), "--data-dir", str(tmp_path), *FLAGS]
    code, out, _ = run(argv, capsys)
    snap = tmp_path / "snapshots" / out.strip()
    before = tree(snap)
    code, out2, err = run(argv, capsys)
    assert (code, out2) == (1, "") and err.startswith("error: ")
    assert tree(snap) == before
    assert snapshot_dirs(tmp_path / "snapshots") == [snap.name]


def test_later_second_creates_second_snapshot(tmp_path, capsys):
    build = make_build(tmp_path)
    argv = [str(build), "--data-dir", str(tmp_path), *FLAGS]
    _, first, _ = run(argv, capsys)
    code, second, _ = run(argv, capsys, clock_at(T0 + timedelta(seconds=1)))
    assert code == 0 and first != second
    assert snapshot_dirs(tmp_path / "snapshots") == sorted(
        [first.strip(), second.strip()]
    )


def test_interrupt_exits_130_and_leaves_nothing(tmp_path, capsys):
    build = make_build(tmp_path)

    def interrupted():
        raise KeyboardInterrupt

    code, out, err = run([str(build), "--data-dir", str(tmp_path), *FLAGS],
                         capsys, interrupted)  # fmt: skip
    assert (code, out) == (130, "") and "interrupted" in err
    assert snapshot_dirs(tmp_path / "snapshots") == []


def test_command_is_listed_in_data_help(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["data", "--help"])
    assert "snapshot-freeze" in capsys.readouterr().out


def test_calendar_reader_returns_source(tmp_path):
    from screener.data.quality_report_calendar import read_calendar_source

    build = make_build(tmp_path)
    assert read_calendar_source(build).as_dict() == REPORT["calendar"]
    assert isinstance(build, Path)
