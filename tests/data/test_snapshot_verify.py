import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from screener.calendars.protocol import CalendarSource
from screener.cli import main
from screener.data.snapshot_freeze import SnapshotMetadata, SourceUrl, freeze
from screener.data.snapshot_verify import SnapshotVerifyError, verify
from screener.domain.enums import AdjustmentMode

# Synthetic data (synthetic=True): tiny hand-made files, not from any provider.
REPORT = {"tickers": [], "failed_tickers": []}


def make_snapshot(tmp_path: Path) -> Path:
    build = tmp_path / "build"
    (build / "bars").mkdir(parents=True)
    (build / "bars" / "AAA.parquet").write_bytes(b"abc")
    (build / "a.txt").write_bytes(b"a")
    (build / "quality_report.json").write_text(json.dumps(REPORT), encoding="utf-8")
    metadata = SnapshotMetadata(
        provider_name="synthetic",
        provider_version="1.0",
        source_urls=[SourceUrl("https://example.test/a", "2024-01-01T00:00:00+00:00")],
        universe_snapshot_id="u-1",
        adjustment_modes=[AdjustmentMode.RAW],
        calendar_source=CalendarSource("nyse", "1", "XNYS"),
        normalization_version="n-1",
    )
    return freeze(
        build,
        tmp_path / "snapshots",
        metadata,
        lambda: datetime(2024, 1, 2, tzinfo=UTC),
    )


@pytest.fixture
def snap(tmp_path: Path) -> Path:
    return make_snapshot(tmp_path)


def edit_manifest(snap: Path, change) -> None:
    path = snap / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def tree(path: Path) -> dict[str, bytes]:
    return {
        p.relative_to(path).as_posix(): p.read_bytes()
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def test_unmodified_snapshot_is_ok(snap):
    result = verify(snap)
    assert result.ok
    assert (result.missing, result.extra, result.modified) == ((), (), ())


def test_verify_leaves_snapshot_unchanged(snap):
    before = tree(snap)
    verify(snap)
    assert tree(snap) == before


def test_changed_byte_is_modified(snap):
    (snap / "bars" / "AAA.parquet").write_bytes(b"abd")
    result = verify(snap)
    assert result.modified == ("bars/AAA.parquet",)
    assert not result.ok


def test_deleted_file_is_missing(snap):
    (snap / "a.txt").unlink()
    result = verify(snap)
    assert result.missing == ("a.txt",)
    assert not result.ok


def test_extra_files_including_subdir_and_hidden(snap):
    (snap / "new.txt").write_bytes(b"x")
    (snap / "bars" / "deep").mkdir()
    (snap / "bars" / "deep" / "y.txt").write_bytes(b"y")
    (snap / ".hidden").write_bytes(b"h")
    result = verify(snap)
    assert result.extra == (".hidden", "bars/deep/y.txt", "new.txt")


def test_wrong_stored_snapshot_hash(snap):
    edit_manifest(snap, lambda d: d.update(snapshot_hash="0" * 64))
    result = verify(snap)
    assert not result.snapshot_hash_matches
    assert result.stored_snapshot_hash == "0" * 64
    assert result.computed_snapshot_hash != "0" * 64
    assert not result.ok


def test_edited_files_entry_is_hash_mismatch_and_modified(snap):
    edit_manifest(snap, lambda d: d["files"].update({"a.txt": "1" * 64}))
    result = verify(snap)
    assert not result.snapshot_hash_matches
    assert result.modified == ("a.txt",)


def test_missing_manifest(snap):
    (snap / "manifest.json").unlink()
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


def test_manifest_not_json(snap):
    (snap / "manifest.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


def test_manifest_not_object(snap):
    (snap / "manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(schema_version=2),
        lambda d: d.pop("schema_version"),
        lambda d: d.pop("files"),
        lambda d: d.update(files=[]),
        lambda d: d.update(files={"a.txt": "short"}),
        lambda d: d.update(files={"a.txt": 5}),
        lambda d: d.pop("snapshot_hash"),
        lambda d: d.update(snapshot_hash="xyz"),
    ],
)
def test_malformed_manifest(snap, change):
    edit_manifest(snap, change)
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


def test_missing_dir(tmp_path):
    with pytest.raises(SnapshotVerifyError):
        verify(tmp_path / "nope")


def test_file_instead_of_dir(tmp_path):
    (tmp_path / "f").write_bytes(b"x")
    with pytest.raises(SnapshotVerifyError):
        verify(tmp_path / "f")


def test_symlink_in_snapshot(snap, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"o")
    os.symlink(outside, snap / "link.txt")
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


@pytest.mark.parametrize("bad", ["../outside.txt", "/etc/passwd", "a/../b", "a//b"])
def test_path_traversal_in_manifest(snap, bad):
    edit_manifest(snap, lambda d: d["files"].update({bad: "2" * 64}))
    with pytest.raises(SnapshotVerifyError):
        verify(snap)


def test_several_problems_reported_together(snap):
    (snap / "a.txt").unlink()
    (snap / "bars" / "AAA.parquet").write_bytes(b"zzz")
    (snap / "extra.txt").write_bytes(b"e")
    result = verify(snap)
    assert result.missing == ("a.txt",)
    assert result.modified == ("bars/AAA.parquet",)
    assert result.extra == ("extra.txt",)


def test_cli_ok_exit_zero(snap, capsys):
    assert main(["data", "snapshot-verify", str(snap)]) == 0
    assert capsys.readouterr().out == f"ok: {snap}\n"


def test_cli_problems_one_line_each_exit_one(snap, capsys):
    (snap / "a.txt").unlink()
    (snap / "bars" / "AAA.parquet").write_bytes(b"zzz")
    (snap / "extra.txt").write_bytes(b"e")
    assert main(["data", "snapshot-verify", str(snap)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "missing: a.txt",
        "extra: extra.txt",
        "modified: bars/AAA.parquet",
        f"failed: {snap}",
    ]


def test_cli_hash_mismatch_shows_both_hashes(snap, capsys):
    edit_manifest(snap, lambda d: d.update(snapshot_hash="0" * 64))
    assert main(["data", "snapshot-verify", str(snap)]) == 1
    out = capsys.readouterr().out
    assert "stored " + "0" * 64 in out
    assert "recomputed" in out


def test_cli_error_is_one_line_exit_one(tmp_path, capsys):
    assert main(["data", "snapshot-verify", str(tmp_path / "nope")]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and len(err.splitlines()) == 1


def test_cli_missing_argument_exit_two(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["data", "snapshot-verify"])
    assert excinfo.value.code == 2
