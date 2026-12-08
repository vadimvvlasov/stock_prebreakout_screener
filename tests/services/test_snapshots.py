import json
from pathlib import Path

import pytest

from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotHasher
from screener.domain.enums import AdjustmentMode, PitLabel
from screener.services.models import (
    DataKind,
    DataQualitySummary,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.snapshots import FilesystemSnapshotCatalog, SnapshotService
from tests.support.services import FakeSnapshotCatalog


def make_snapshot(root: Path, name: str, **extra: object) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "bars.txt").write_text("abc")
    files = SnapshotHasher().file_hashes(directory, ["bars.txt"])
    manifest = {
        "schema_version": 1,
        "snapshot_hash": SnapshotHasher.snapshot_hash(files),
        "files": files,
        **extra,
    }
    (directory / MANIFEST_NAME).write_text(json.dumps(manifest))
    return directory


def listing(root: Path) -> tuple[SnapshotInfo, ...]:
    return SnapshotService(FilesystemSnapshotCatalog(root)).list_snapshots()


def test_list_snapshots_empty_root_returns_empty(tmp_path):
    assert listing(tmp_path) == ()


def test_list_snapshots_missing_root_returns_empty(tmp_path):
    assert listing(tmp_path / "nope") == ()


def test_list_snapshots_reads_kind_and_pit_labels_from_manifest(tmp_path):
    make_snapshot(
        tmp_path, "s1", data_kind="synthetic", pit_labels=["SURVIVORSHIP_BIASED"]
    )
    (info,) = listing(tmp_path)
    assert (info.snapshot_id, info.status, info.data_kind, info.pit_labels) == (
        "s1",
        SnapshotStatus.OK,
        DataKind.SYNTHETIC,
        (PitLabel.SURVIVORSHIP_BIASED,),
    )


def test_list_snapshots_missing_optional_keys_are_unknown_not_defaulted(tmp_path):
    make_snapshot(tmp_path, "s1")
    (info,) = listing(tmp_path)
    assert (info.status, info.data_kind, info.pit_labels) == (
        SnapshotStatus.OK,
        None,
        None,
    )


def test_list_snapshots_directory_without_manifest_is_invalid(tmp_path):
    (tmp_path / "bad").mkdir()
    make_snapshot(tmp_path, "good")
    assert [(i.snapshot_id, i.status) for i in listing(tmp_path)] == [
        ("bad", SnapshotStatus.INVALID),
        ("good", SnapshotStatus.OK),
    ]


def test_list_snapshots_modified_file_is_invalid(tmp_path):
    directory = make_snapshot(tmp_path, "s1")
    (directory / "bars.txt").write_text("changed")
    assert listing(tmp_path)[0].status is SnapshotStatus.INVALID


@pytest.mark.parametrize(
    "extra", [{"data_kind": "fake"}, {"pit_labels": "PIT_COMPLETE"}, {"pit_labels": ["X"]}]
)
def test_list_snapshots_malformed_optional_keys_are_invalid(tmp_path, extra):
    make_snapshot(tmp_path, "s1", **extra)
    info = listing(tmp_path)[0]
    assert (info.status, info.data_kind, info.pit_labels) == (
        SnapshotStatus.INVALID,
        None,
        None,
    )


def test_list_snapshots_ignores_staging_dirs_and_plain_files(tmp_path):
    (tmp_path / ".staging-x").mkdir()
    (tmp_path / "note.txt").write_text("x")
    assert listing(tmp_path) == ()


def test_catalog_get_unknown_returns_none(tmp_path):
    assert FilesystemSnapshotCatalog(tmp_path).get("missing") is None


@pytest.mark.parametrize("name", ["", "..", "a/b", ".staging-x"])
def test_catalog_get_rejects_path_like_ids(tmp_path, name):
    assert FilesystemSnapshotCatalog(tmp_path).get(name) is None


def test_service_returns_what_the_catalog_lists():
    info = SnapshotInfo("a", SnapshotStatus.OK, DataKind.REAL, None)
    assert SnapshotService(FakeSnapshotCatalog([info])).list_snapshots() == (info,)


FULL_MANIFEST = {
    "provider": {"name": "yfinance", "version": "0.2.40"},
    "universe_snapshot_id": "u-2026-01",
    "adjustment_modes": ["split_adjusted"],
    "data_through": "2026-01-02",
    "pit_limitations": ["Current universe only"],
    "coverage": [
        {"symbol": "A", "expected_sessions": 10, "present_sessions": 10},
        {"symbol": "B", "expected_sessions": 10, "present_sessions": 8},
    ],
    "failed_symbols": [{"symbol": "C"}],
}


def test_catalog_reads_provenance_facts_from_manifest(tmp_path):
    make_snapshot(tmp_path, "s1", **FULL_MANIFEST)
    info = FilesystemSnapshotCatalog(tmp_path).get("s1")
    assert (info.provider_id, info.provider_version, info.universe_snapshot_id) == (
        "yfinance", "0.2.40", "u-2026-01",
    )
    assert len(info.snapshot_hash) == 64
    assert info.adjustment_mode is AdjustmentMode.SPLIT_ADJUSTED
    assert info.data_through.isoformat() == "2026-01-02"
    assert info.pit_limitations == ("Current universe only",)
    # 2 coverage rows, 1 failed symbol, 10 + 10 expected and 10 + 8 present sessions.
    assert info.data_quality == DataQualitySummary(2, 1, 20, 18)


def test_catalog_missing_facts_are_none(tmp_path):
    make_snapshot(tmp_path, "s1")
    info = FilesystemSnapshotCatalog(tmp_path).get("s1")
    facts = (info.provider_id, info.universe_snapshot_id, info.adjustment_mode)
    assert facts + (info.data_through, info.pit_limitations, info.data_quality) == (None,) * 6


def test_catalog_several_adjustment_modes_leave_mode_unknown(tmp_path):
    make_snapshot(tmp_path, "s1", adjustment_modes=["raw", "split_adjusted"])
    assert FilesystemSnapshotCatalog(tmp_path).get("s1").adjustment_mode is None


@pytest.mark.parametrize(
    "extra",
    [
        {"pit_labels": ["PIT_COMPLETE", "SURVIVORSHIP_BIASED"]},
        {"pit_labels": ["PIT_COMPLETE"], "pit_limitations": ["Delisted names missing"]},
        {"pit_labels": []},
        {"adjustment_modes": ["adjusted"]},
        {"data_through": "yesterday"},
        {"provider": "yfinance"},
        {"pit_limitations": "none"},
        {"coverage": [{"symbol": "A"}], "failed_symbols": []},
    ],
)
def test_catalog_contradictory_or_malformed_facts_make_snapshot_invalid(tmp_path, extra):
    make_snapshot(tmp_path, "s1", **extra)
    assert FilesystemSnapshotCatalog(tmp_path).get("s1").status is SnapshotStatus.INVALID
