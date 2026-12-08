"""Snapshot listing: filesystem catalog over frozen snapshots plus the service."""

import json
from collections.abc import Sequence
from pathlib import Path

from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotError
from screener.data.snapshot_verify import verify
from screener.domain.enums import PitLabel
from screener.services.models import DataKind, SnapshotInfo, SnapshotStatus
from screener.services.ports import SnapshotCatalog


class FilesystemSnapshotCatalog:
    """Reads ``<root>/<snapshot_id>/manifest.json``, verifying each snapshot.

    ``data_kind`` and ``pit_labels`` are optional manifest keys; when absent they
    stay ``None`` (unknown), they are never defaulted. A directory that fails
    verification or has malformed optional keys is listed as invalid.
    """

    def __init__(self, root: Path) -> None:
        self._root = root

    def list(self) -> Sequence[SnapshotInfo]:
        if not self._root.is_dir():
            return []
        return [
            self._inspect(path)
            for path in sorted(self._root.iterdir())
            if path.is_dir() and not path.name.startswith(".")
        ]

    def get(self, snapshot_id: str) -> SnapshotInfo | None:
        path = self._root / snapshot_id
        if not snapshot_id or Path(snapshot_id).name != snapshot_id:
            return None
        if snapshot_id.startswith(".") or not path.is_dir():
            return None
        return self._inspect(path)

    def _inspect(self, path: Path) -> SnapshotInfo:
        try:
            if not verify(path).ok:
                return self._invalid(path.name)
            data = json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
            return SnapshotInfo(
                path.name, SnapshotStatus.OK, _data_kind(data), _pit_labels(data)
            )
        except (SnapshotError, OSError, ValueError, TypeError):
            return self._invalid(path.name)

    @staticmethod
    def _invalid(snapshot_id: str) -> SnapshotInfo:
        return SnapshotInfo(snapshot_id, SnapshotStatus.INVALID, None, None)


def _data_kind(manifest: dict[str, object]) -> DataKind | None:
    value = manifest.get("data_kind")
    return None if value is None else DataKind(value)


def _pit_labels(manifest: dict[str, object]) -> tuple[PitLabel, ...] | None:
    value = manifest.get("pit_labels")
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError("pit_labels must be a list")
    return tuple(PitLabel(item) for item in value)


class SnapshotService:
    def __init__(self, catalog: SnapshotCatalog) -> None:
        self._catalog = catalog

    def list_snapshots(self) -> tuple[SnapshotInfo, ...]:
        return tuple(self._catalog.list())
