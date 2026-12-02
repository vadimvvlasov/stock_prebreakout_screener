import hashlib
import json
import shutil
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from screener.calendars.protocol import CalendarSource
from screener.data.snapshot_freeze import (
    BuildDirError,
    MissingMetadataError,
    NaiveClockError,
    QualityReportError,
    SnapshotExistsError,
    SnapshotMetadata,
    SnapshotWriter,
    SourceUrl,
    freeze,
)
from screener.domain.enums import AdjustmentMode

# Synthetic data (synthetic=True): tiny hand-made files, not from any provider.
NOW = datetime(2024, 1, 2, 3, 4, 5, 999, tzinfo=UTC)
SHA_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
SHA_A = "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb"
REPORT = {
    "tickers": [
        {
            "symbol": "AAA",
            "fetch_status": "ok",
            "first_date": "2024-01-02",
            "last_date": "2024-01-08",
            "expected_sessions": 5,
            "present_sessions": 5,
            "missing_sessions": 0,
        },
        {
            "symbol": "BBB",
            "fetch_status": "failed",
            "first_date": None,
            "last_date": None,
            "expected_sessions": 5,
            "present_sessions": 0,
            "missing_sessions": 5,
        },
    ],
    "failed_tickers": [
        {
            "symbol": "BBB",
            "reason": "no data",
            "error": "KeyError",
            "attempts": 3,
            "logged_at": "2024-01-01T00:00:00+00:00",
        }
    ],
}


def clock() -> datetime:
    return NOW


def make_metadata(**changes) -> SnapshotMetadata:
    values = {
        "provider_name": "synthetic",
        "provider_version": "1.0",
        "source_urls": [
            SourceUrl("https://example.test/a", "2024-01-01T00:00:00+00:00")
        ],
        "universe_snapshot_id": "u-1",
        "adjustment_modes": [AdjustmentMode.RAW, AdjustmentMode.SPLIT_ADJUSTED],
        "calendar_source": CalendarSource("nyse", "1", "XNYS"),
        "normalization_version": "n-1",
    }
    values.update(changes)
    return SnapshotMetadata(**values)


@pytest.fixture
def build_dir(tmp_path: Path) -> Path:
    root = tmp_path / "build"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"a")
    (root / "sub" / "b.bin").write_bytes(b"abc")
    (root / "quality_report.json").write_text(json.dumps(REPORT), encoding="utf-8")
    return root


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "snapshots"


def manifest_of(snapshot: Path) -> dict:
    return json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))


def tree(path: Path) -> dict[str, bytes]:
    return {
        p.relative_to(path).as_posix(): p.read_bytes()
        for p in sorted(path.rglob("*"))
        if p.is_file()
    }


def test_freeze_build_dir_copies_files_byte_identical(build_dir, root):
    before = tree(build_dir)
    snapshot = freeze(build_dir, root, make_metadata(), clock)
    assert tree(snapshot).keys() == {*before, "manifest.json"}
    assert {k: v for k, v in tree(snapshot).items() if k != "manifest.json"} == before
    assert tree(build_dir) == before


def test_freeze_files_checksums_match_hand_computed_sha256(build_dir, root):
    # sha256("a") and sha256("abc") are the well-known test vectors.
    files = manifest_of(freeze(build_dir, root, make_metadata(), clock))["files"]
    assert files["a.txt"] == SHA_A
    assert files["sub/b.bin"] == SHA_ABC
    assert "manifest.json" not in files


def test_freeze_snapshot_hash_follows_documented_rule(build_dir, root):
    manifest = manifest_of(freeze(build_dir, root, make_metadata(), clock))
    lines = "".join(f"{p}:{h}\n" for p, h in sorted(manifest["files"].items()))
    expected = hashlib.sha256(lines.encode()).hexdigest()
    assert manifest["snapshot_hash"] == expected


def test_freeze_snapshot_id_is_utc_time_plus_hash_prefix(build_dir, root):
    snapshot = freeze(build_dir, root, make_metadata(), clock)
    manifest = manifest_of(snapshot)
    assert snapshot.name == "20240102T030405Z" + manifest["snapshot_hash"][:8]
    assert manifest["snapshot_id"] == snapshot.name
    assert snapshot.parent == root


def test_freeze_non_utc_clock_is_converted_to_utc(build_dir, root):
    local = datetime(2024, 1, 2, 5, 4, 5, tzinfo=timezone(timedelta(hours=2)))
    manifest = manifest_of(freeze(build_dir, root, make_metadata(), lambda: local))
    assert manifest["created_at"] == "2024-01-02T03:04:05+00:00"
    assert manifest["snapshot_id"].startswith("20240102T030405Z")


def test_freeze_manifest_has_metadata_fields(build_dir, root):
    manifest = manifest_of(freeze(build_dir, root, make_metadata(), clock))
    assert manifest["schema_version"] == 1
    assert manifest["provider"] == {"name": "synthetic", "version": "1.0"}
    assert manifest["source_urls"] == [
        {"url": "https://example.test/a", "retrieved_at": "2024-01-01T00:00:00+00:00"}
    ]
    assert manifest["universe_snapshot_id"] == "u-1"
    assert manifest["adjustment_modes"] == ["raw", "split_adjusted"]
    assert manifest["calendar_source"] == {
        "name": "nyse",
        "version": "1",
        "calendar": "XNYS",
    }
    assert manifest["normalization_version"] == "n-1"
    assert manifest["created_at"] == "2024-01-02T03:04:05+00:00"


def test_freeze_manifest_coverage_comes_from_quality_report(build_dir, root):
    coverage = manifest_of(freeze(build_dir, root, make_metadata(), clock))["coverage"]
    assert coverage[0] == {
        "symbol": "AAA",
        "first_date": "2024-01-02",
        "last_date": "2024-01-08",
        "expected_sessions": 5,
        "present_sessions": 5,
    }
    assert [c["symbol"] for c in coverage] == ["AAA", "BBB"]


def test_freeze_failed_symbols_are_preserved_with_reasons(build_dir, root):
    failed = manifest_of(freeze(build_dir, root, make_metadata(), clock))[
        "failed_symbols"
    ]
    assert failed == REPORT["failed_tickers"]


def test_freeze_manifest_text_is_deterministic(build_dir, root):
    text = (
        freeze(build_dir, root, make_metadata(), clock) / "manifest.json"
    ).read_text()
    data = json.loads(text)
    assert text == json.dumps(data, indent=2, sort_keys=True) + "\n"


def test_freeze_same_files_give_same_hash_regardless_of_time(build_dir, root):
    first = manifest_of(freeze(build_dir, root, make_metadata(), clock))
    later = lambda: NOW + timedelta(days=1)
    second = manifest_of(freeze(build_dir, root, make_metadata(), later))
    assert first["snapshot_hash"] == second["snapshot_hash"]
    assert first["snapshot_id"] != second["snapshot_id"]


def test_freeze_one_changed_byte_gives_different_hash(build_dir, root):
    first = manifest_of(freeze(build_dir, root, make_metadata(), clock))
    (build_dir / "a.txt").write_bytes(b"b")
    second = manifest_of(freeze(build_dir, root, make_metadata(), clock))
    assert first["snapshot_hash"] != second["snapshot_hash"]


def test_freeze_existing_snapshot_raises_and_stays_untouched(build_dir, root):
    snapshot = freeze(build_dir, root, make_metadata(), clock)
    before = tree(snapshot)
    with pytest.raises(SnapshotExistsError):
        freeze(build_dir, root, make_metadata(), clock)
    assert tree(snapshot) == before
    assert [p.name for p in root.iterdir()] == [snapshot.name]


@pytest.mark.parametrize(
    "field,value",
    [
        ("provider_name", ""),
        ("provider_name", None),
        ("provider_version", " "),
        ("universe_snapshot_id", ""),
        ("adjustment_modes", []),
        ("calendar_source", None),
        ("normalization_version", ""),
    ],
)
def test_freeze_missing_metadata_raises_and_creates_nothing(
    build_dir, root, field, value
):
    with pytest.raises(MissingMetadataError, match=field):
        freeze(build_dir, root, make_metadata(**{field: value}), clock)
    assert not root.exists()


def test_freeze_unknown_adjustment_mode_raises(build_dir, root):
    with pytest.raises(ValueError):
        freeze(build_dir, root, make_metadata(adjustment_modes=["bogus"]), clock)
    assert not root.exists()


def test_freeze_naive_clock_raises_and_creates_nothing(build_dir, root):
    with pytest.raises(NaiveClockError):
        freeze(build_dir, root, make_metadata(), lambda: datetime(2024, 1, 1))
    assert not root.exists()


@pytest.mark.parametrize("content", [None, "not json", '{"tickers": []}'])
def test_freeze_bad_quality_report_raises_and_creates_nothing(build_dir, root, content):
    report = build_dir / "quality_report.json"
    if content is None:
        report.unlink()
    else:
        report.write_text(content)
    with pytest.raises(QualityReportError):
        freeze(build_dir, root, make_metadata(), clock)
    assert not root.exists()


def test_freeze_empty_build_dir_raises_and_creates_nothing(tmp_path, root):
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "emptydir").mkdir()
    with pytest.raises(BuildDirError):
        freeze(empty, root, make_metadata(), clock)
    assert not root.exists()


def test_freeze_missing_build_dir_raises_and_creates_nothing(tmp_path, root):
    with pytest.raises(BuildDirError):
        freeze(tmp_path / "nope", root, make_metadata(), clock)
    assert not root.exists()


def test_freeze_build_dir_with_symlink_raises_and_creates_nothing(build_dir, root):
    (build_dir / "link.txt").symlink_to(build_dir / "a.txt")
    with pytest.raises(BuildDirError, match="symlink"):
        freeze(build_dir, root, make_metadata(), clock)
    assert not root.exists()


def test_freeze_failure_mid_copy_leaves_nothing_at_final_id(build_dir, root):
    calls = []

    def failing_copy(source: Path, target: Path) -> None:
        calls.append(source)
        if len(calls) == 2:
            raise OSError("disk full")
        shutil.copyfile(source, target)

    with pytest.raises(OSError, match="disk full"):
        freeze(build_dir, root, make_metadata(), clock, SnapshotWriter(failing_copy))
    assert len(calls) == 2
    assert list(root.iterdir()) == []
