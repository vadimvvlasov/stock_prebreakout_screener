import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from screener import cli
from screener.cli import main
from screener.universe import (
    EmptyBodyError,
    HttpResponse,
    SnapshotExistsError,
    UnexpectedStatusError,
)
from screener.universe.snapshot_job import (
    SnapshotJobError,
    find_previous_snapshot,
    run_universe_snapshot,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "nasdaq_trader"
BASE = "https://www.nasdaqtrader.com/dynamic/symdir/"
MOMENT = datetime(2026, 12, 2, 14, 30, 5, tzinfo=UTC)
LATER = MOMENT + timedelta(days=1)
NAME = "20261202T143005Z"
LATER_NAME = "20261203T143005Z"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


NASDAQ = fixture_bytes("nasdaqlisted_valid.txt")
OTHER = fixture_bytes("otherlisted_valid.txt")


class FakeClient:
    def __init__(self, nasdaq=NASDAQ, other=OTHER, status=200) -> None:
        self.responses = {
            BASE + "nasdaqlisted.txt": HttpResponse(status, {}, nasdaq),
            BASE + "otherlisted.txt": HttpResponse(status, {}, other),
        }

    def get(self, url: str) -> HttpResponse:
        return self.responses[url]


def run(tmp_path: Path, client=None, moment=MOMENT):
    return run_universe_snapshot(
        client or FakeClient(), lambda: moment, tmp_path / "raw", tmp_path / "parsed"
    )


def dirs(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


def test_run_creates_raw_and_parsed_directories_with_same_name(tmp_path):
    result = run(tmp_path)

    assert dirs(tmp_path / "raw") == [NAME]
    assert dirs(tmp_path / "parsed") == [NAME]
    assert result.name == NAME
    raw = tmp_path / "raw" / NAME
    assert sorted(p.name for p in raw.iterdir()) == [
        "nasdaqlisted.txt",
        "nasdaqlisted.txt.json",
        "otherlisted.txt",
        "otherlisted.txt.json",
    ]


def test_run_writes_parquet_files_and_snapshot_json(tmp_path):
    run(tmp_path)

    parsed = tmp_path / "parsed" / NAME
    listings = pd.read_parquet(parsed / "listings.parquet")
    eligibility = pd.read_parquet(parsed / "eligibility.parquet")
    # 3 nasdaq rows + 5 other rows in the fixtures
    assert len(listings) == 8
    assert len(eligibility) == 8
    assert pd.read_parquet(parsed / "needs_review.parquet").empty
    snapshot = json.loads((parsed / "snapshot.json").read_text())
    assert snapshot["file_creation_time"] == {
        "nasdaqlisted.txt": "1202202614:30",
        "otherlisted.txt": "1202202614:30",
    }
    assert snapshot["raw_directory"] == NAME
    assert sum(snapshot["decision_counts"].values()) == 8
    assert set(snapshot["decision_counts"]) == {"include", "exclude", "review"}


def test_run_decision_counts_match_eligibility_rows(tmp_path):
    run(tmp_path)

    parsed = tmp_path / "parsed" / NAME
    eligibility = pd.read_parquet(parsed / "eligibility.parquet")
    snapshot = json.loads((parsed / "snapshot.json").read_text())
    for decision in ("include", "exclude", "review"):
        expected = int((eligibility["decision"] == decision).sum())
        assert snapshot["decision_counts"][decision] == expected


def test_review_rows_are_stored_separately_from_listings(tmp_path):
    bad = OTHER.replace(b"File Creation", b"ZZ|Bad|Q|ZZ|N|100|N|ZZ\nFile Creation")
    run(tmp_path, FakeClient(other=bad))

    parsed = tmp_path / "parsed" / NAME
    review = pd.read_parquet(parsed / "needs_review.parquet")
    assert list(review["raw_line"]) == ["ZZ|Bad|Q|ZZ|N|100|N|ZZ"]
    assert "ZZ" not in set(pd.read_parquet(parsed / "listings.parquet")["symbol"])
    assert "ZZ" not in set(pd.read_parquet(parsed / "eligibility.parquet")["symbol"])


def test_first_run_has_no_diff(tmp_path):
    result = run(tmp_path)

    assert result.diff_summary is None
    assert result.previous_name is None
    assert not (tmp_path / "parsed" / NAME / "diff").exists()


def test_second_run_writes_diff_with_hand_counted_changes(tmp_path):
    run(tmp_path)
    # Second day: DD removed, FF added, AAPL renamed text (changed), 6 untouched.
    other = OTHER.replace(
        b"DD|Delta Bzx Corp|Z|DD|N|100|N|DD\n",
        b"FF|Zeta Corp|N|FF|N|100|N|FF\n",
    )
    nasdaq = NASDAQ.replace(b"Apple Inc.", b"Apple Incorporated")
    result = run(tmp_path, FakeClient(nasdaq, other), LATER)

    diff_dir = tmp_path / "parsed" / LATER_NAME / "diff"
    summary = json.loads((diff_dir / "summary.json").read_text())
    assert (diff_dir / "diff.parquet").is_file()
    assert result.previous_name == NAME
    assert summary["added"] == 1
    assert summary["removed"] == 1
    assert summary["renamed"] == 0
    assert summary["changed"] == 1
    assert summary["unchanged"] == 6
    assert summary["previous_file_creation_time"] == (
        "nasdaqlisted.txt=1202202614:30; otherlisted.txt=1202202614:30"
    )


@pytest.mark.parametrize(
    ("client", "exception"),
    [
        (FakeClient(status=503), UnexpectedStatusError),
        (FakeClient(nasdaq=b""), EmptyBodyError),
    ],
)
def test_download_failure_leaves_no_directories(tmp_path, client, exception):
    with pytest.raises(exception):
        run(tmp_path, client)

    assert dirs(tmp_path / "raw") == []
    assert dirs(tmp_path / "parsed") == []


@pytest.mark.parametrize(
    "nasdaq",
    [
        NASDAQ.replace(b"Symbol|Security Name", b"Ticker|Security Name"),
        NASDAQ.replace(b"File Creation Time", b"Footer Missing"),
        NASDAQ.replace(b"Apple", b"Caf\xe9"),
    ],
    ids=["bad-header", "missing-footer", "invalid-utf8"],
)
def test_broken_file_fails_keeps_raw_and_writes_no_parsed(tmp_path, nasdaq):
    with pytest.raises(Exception, match="nasdaqlisted.txt"):
        run(tmp_path, FakeClient(nasdaq=nasdaq))

    assert dirs(tmp_path / "raw") == [NAME]
    assert dirs(tmp_path / "parsed") == []


def test_failed_run_is_not_used_as_previous_snapshot(tmp_path):
    run(tmp_path)
    broken = NASDAQ.replace(b"File Creation Time", b"Footer Missing")
    with pytest.raises(SnapshotJobError):
        run(tmp_path, FakeClient(nasdaq=broken), LATER)

    third = LATER + timedelta(days=1)
    result = run(tmp_path, moment=third)

    assert result.previous_name == NAME


def test_symbol_in_both_files_fails_without_parsed_directory(tmp_path):
    other = OTHER.replace(
        b"File Creation", b"AAPL|Dup|N|AAPL|N|100|N|AAPL\nFile Creation"
    )
    with pytest.raises(SnapshotJobError, match="AAPL"):
        run(tmp_path, FakeClient(other=other))

    assert dirs(tmp_path / "parsed") == []


def test_zero_listings_fails_without_parsed_directory(tmp_path):
    header, footer = NASDAQ.splitlines()[0], NASDAQ.splitlines()[-1]
    other_header, other_footer = OTHER.splitlines()[0], OTHER.splitlines()[-1]
    empty_nasdaq = header + b"\n" + footer + b"\n"
    empty_other = other_header + b"\n" + other_footer + b"\n"
    with pytest.raises(SnapshotJobError, match="no listings"):
        run(tmp_path, FakeClient(empty_nasdaq, empty_other))

    assert dirs(tmp_path / "parsed") == []


def test_existing_parsed_directory_fails_and_is_not_overwritten(tmp_path):
    existing = tmp_path / "parsed" / NAME
    existing.mkdir(parents=True)
    (existing / "marker").write_text("keep")

    with pytest.raises(SnapshotExistsError):
        run(tmp_path)

    assert (existing / "marker").read_text() == "keep"
    assert dirs(tmp_path / "raw") == []


def test_crash_during_build_leaves_no_visible_directory(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("screener.universe.snapshot_job.eligibility_to_frame", boom)
    with pytest.raises(RuntimeError):
        run(tmp_path)

    assert dirs(tmp_path / "parsed") == []


def test_find_previous_ignores_temp_incomplete_and_later_directories(tmp_path):
    root = tmp_path
    for name, complete in (
        ("20261201T000000Z", True),
        ("20261130T000000Z", True),
        ("20261202T000000Z", False),  # no snapshot.json
        ("20261205T000000Z", True),  # later than the new snapshot
    ):
        (root / name).mkdir()
        if complete:
            (root / name / "snapshot.json").write_text("{}")
    (root / ".tmp-20261203T000000Z").mkdir()

    assert find_previous_snapshot(root, "20261203T000000Z") == root / "20261201T000000Z"


# --- CLI ---------------------------------------------------------------


def patch_cli(monkeypatch, client, moment):
    monkeypatch.setattr(cli, "UrllibHttpClient", lambda: client)
    monkeypatch.setattr(cli, "_utc_now", lambda: moment)


def test_cli_first_run_prints_no_previous_and_exits_zero(tmp_path, monkeypatch, capsys):
    patch_cli(monkeypatch, FakeClient(), MOMENT)

    code = main(["data", "universe-snapshot", "--data-dir", str(tmp_path)])

    out = capsys.readouterr().out
    assert code == 0
    assert "no previous snapshot" in out
    assert (tmp_path / "raw" / "nasdaq_trader" / NAME).is_dir()
    assert (tmp_path / "universe" / NAME / "listings.parquet").is_file()


def test_cli_second_run_prints_diff_counts(tmp_path, monkeypatch, capsys):
    patch_cli(monkeypatch, FakeClient(), MOMENT)
    main(["data", "universe-snapshot", "--data-dir", str(tmp_path)])
    capsys.readouterr()
    patch_cli(monkeypatch, FakeClient(), LATER)

    code = main(["data", "universe-snapshot", "--data-dir", str(tmp_path)])

    assert code == 0
    assert (
        "added=0, removed=0, renamed=0, changed=0, unchanged=8"
        in capsys.readouterr().out
    )


def test_cli_failure_exits_nonzero_with_reason_on_stderr(tmp_path, monkeypatch, capsys):
    patch_cli(monkeypatch, FakeClient(status=500), MOMENT)

    code = main(["data", "universe-snapshot", "--data-dir", str(tmp_path)])

    captured = capsys.readouterr()
    assert code == 1
    assert "HTTP 500" in captured.err
    assert not (tmp_path / "universe").exists()


def test_cli_help_shows_command_and_data_dir_option(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["data", "universe-snapshot", "--help"])

    assert excinfo.value.code == 0
    assert "--data-dir" in capsys.readouterr().out
