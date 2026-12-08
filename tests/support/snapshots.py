"""Hand-made frozen snapshots on disk (manifest plus one hashed file)."""

import json
from pathlib import Path

from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotHasher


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
