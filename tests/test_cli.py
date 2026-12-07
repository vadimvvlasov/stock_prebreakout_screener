import subprocess
import sys

import pytest

import screener
from screener.cli import main


def run_expecting_exit(argv, capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(argv)
    captured = capsys.readouterr()
    return excinfo.value.code, captured


def test_version_command_prints_version_and_returns_zero(capsys):
    code = main(["version"])

    assert code == 0
    assert capsys.readouterr().out == f"{screener.__version__}\n"


def test_version_command_prints_current_release(capsys):
    main(["version"])

    assert capsys.readouterr().out == "0.1.0\n"


def test_help_flag_lists_all_commands_and_exits_zero(capsys):
    code, captured = run_expecting_exit(["--help"], capsys)

    assert code == 0
    for command in ("version", "data", "screen", "backtest"):
        assert command in captured.out


@pytest.mark.parametrize("group", ["backtest"])
def test_group_without_subcommand_prints_help_and_returns_zero(group, capsys):
    code = main([group])

    out = capsys.readouterr().out
    assert code == 0
    assert f"usage: screener {group}" in out
    assert "No commands exist yet" in out


@pytest.mark.parametrize("group", ["backtest"])
def test_group_help_flag_prints_help_and_exits_zero(group, capsys):
    code, captured = run_expecting_exit([group, "--help"], capsys)

    assert code == 0
    assert f"usage: screener {group}" in captured.out
    assert "No commands exist yet" in captured.out


def test_no_arguments_prints_top_level_help_and_returns_two(capsys):
    code = main([])

    out = capsys.readouterr().out
    assert code == 2
    assert "usage: screener" in out
    assert "backtest" in out


def test_unknown_command_exits_two_with_error_on_stderr_only(capsys):
    code, captured = run_expecting_exit(["frobnicate"], capsys)

    assert code == 2
    assert "usage: screener" in captured.err
    assert "frobnicate" in captured.err
    assert captured.out == ""


def test_unknown_option_exits_two_with_error_on_stderr(capsys):
    code, captured = run_expecting_exit(["version", "--bogus"], capsys)

    assert code == 2
    assert "--bogus" in captured.err
    assert captured.out == ""


def test_main_without_argv_reads_sys_argv(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["screener", "version"])

    code = main()

    assert code == 0
    assert capsys.readouterr().out == f"{screener.__version__}\n"


def test_module_run_prints_version_and_exits_zero():
    result = subprocess.run(
        [sys.executable, "-m", "screener.cli", "version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == f"{screener.__version__}\n"


def test_console_script_prints_version_and_exits_zero():
    result = subprocess.run(
        ["uv", "run", "screener", "version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == f"{screener.__version__}\n"


def test_data_without_subcommand_prints_help_and_returns_zero(capsys):
    code = main(["data"])

    out = capsys.readouterr().out
    assert code == 0
    assert "usage: screener data" in out
    assert "snapshot-verify" in out


# --- data download-nasdaq-trader (#94) ---------------------------------------

import urllib.error
from datetime import UTC, datetime

from screener.cli import build_parser, make_download_nasdaq_trader_registrar
from screener.universe import nasdaq_trader_download as ntd

FIXED_NOW = datetime(2026, 12, 2, 14, 30, tzinfo=UTC)
STAMP = "20261202T143000Z"


class FakeClient:
    def __init__(self, status=200, body=b"data|1\n"):
        self.status, self.body, self.urls = status, body, []

    def get(self, url):
        self.urls.append(url)
        return ntd.HttpResponse(self.status, {}, self.body)


def run_download(argv, client, capsys):
    registrar = make_download_nasdaq_trader_registrar(lambda: client, lambda: FIXED_NOW)

    def register_data(subparsers):
        data = subparsers.add_parser("data")
        registrar(data.add_subparsers(dest="data_command"))

    args = build_parser([register_data]).parse_args(["data", *argv])
    code = args.handler(args)
    captured = capsys.readouterr()
    return code, captured


def test_download_prints_directory_and_writes_files(tmp_path, capsys):
    code, captured = run_download(
        ["download-nasdaq-trader", "--root", str(tmp_path)], FakeClient(), capsys
    )

    directory = tmp_path / STAMP
    assert code == 0
    assert captured.out == f"{directory}\n"
    assert captured.err == ""
    assert sorted(p.name for p in directory.iterdir()) == [
        "nasdaqlisted.txt",
        "nasdaqlisted.txt.json",
        "otherlisted.txt",
        "otherlisted.txt.json",
    ]


def test_download_default_root_is_documented(capsys):
    code, captured = run_expecting_exit(
        ["data", "download-nasdaq-trader", "--help"], capsys
    )

    assert code == 0
    assert "data/raw/nasdaq_trader" in captured.out


def test_download_is_listed_in_data_help(capsys):
    code, captured = run_expecting_exit(["data", "--help"], capsys)

    assert code == 0
    assert "download-nasdaq-trader" in captured.out


def test_download_non_200_fails_without_leftovers(tmp_path, capsys):
    code, captured = run_download(
        ["download-nasdaq-trader", "--root", str(tmp_path)],
        FakeClient(status=503),
        capsys,
    )

    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("error:")
    assert ntd.BASE_URL in captured.err and "503" in captured.err
    assert list(tmp_path.iterdir()) == []


def test_download_empty_body_fails_without_leftovers(tmp_path, capsys):
    code, captured = run_download(
        ["download-nasdaq-trader", "--root", str(tmp_path)],
        FakeClient(body=b""),
        capsys,
    )

    assert code == 1
    assert captured.err.startswith("error:")
    assert ntd.BASE_URL in captured.err
    assert list(tmp_path.iterdir()) == []


def test_download_existing_snapshot_fails_and_keeps_files(tmp_path, capsys):
    existing = tmp_path / STAMP
    existing.mkdir()
    (existing / "keep.txt").write_text("old")

    code, captured = run_download(
        ["download-nasdaq-trader", "--root", str(tmp_path)], FakeClient(), capsys
    )

    assert code == 1
    assert captured.err.startswith("error:")
    assert [p.name for p in existing.iterdir()] == ["keep.txt"]
    assert (existing / "keep.txt").read_text() == "old"


def test_urllib_client_wraps_network_errors(monkeypatch):
    class Opener:
        def open(self, url, timeout):
            raise urllib.error.URLError("dns failure")

    monkeypatch.setattr(ntd.urllib.request, "build_opener", lambda *a: Opener())

    with pytest.raises(ntd.NetworkError, match="dns failure"):
        ntd.UrllibHttpClient().get("https://example.test/x")


def test_urllib_client_wraps_timeouts(monkeypatch):
    class Opener:
        def open(self, url, timeout):
            raise TimeoutError("timed out")

    monkeypatch.setattr(ntd.urllib.request, "build_opener", lambda *a: Opener())

    with pytest.raises(ntd.NetworkError, match="timed out"):
        ntd.UrllibHttpClient().get("https://example.test/x")


def test_download_network_error_exits_one_without_traceback(tmp_path, capsys):
    class Failing:
        def get(self, url):
            raise ntd.NetworkError(url, "timed out")

    code, captured = run_download(
        ["download-nasdaq-trader", "--root", str(tmp_path)], Failing(), capsys
    )

    assert code == 1
    assert captured.err.startswith("error:")
    assert captured.out == ""
