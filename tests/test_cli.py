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


@pytest.mark.parametrize("group", ["screen", "backtest"])
def test_group_without_subcommand_prints_help_and_returns_zero(group, capsys):
    code = main([group])

    out = capsys.readouterr().out
    assert code == 0
    assert f"usage: screener {group}" in out
    assert "No commands exist yet" in out


@pytest.mark.parametrize("group", ["screen", "backtest"])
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
