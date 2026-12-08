import json
from pathlib import Path

import pytest

from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotHasher
from screener.domain.enums import PitLabel
from screener.services.models import DataKind, SnapshotInfo, SnapshotStatus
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
    assert listing(tmp_path) == (
        SnapshotInfo(
            "s1",
            SnapshotStatus.OK,
            DataKind.SYNTHETIC,
            (PitLabel.SURVIVORSHIP_BIASED,),
        ),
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
