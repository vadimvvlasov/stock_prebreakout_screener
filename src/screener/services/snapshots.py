"""Snapshot listing: filesystem catalog over frozen snapshots plus the service."""

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from screener.data.snapshot_freeze import MANIFEST_NAME, SnapshotError
from screener.data.snapshot_verify import verify
from screener.domain.enums import AdjustmentMode, PitLabel
from screener.domain.pit import PitLabelSet
from screener.services.models import (
    DataKind,
    DataQualitySummary,
    SnapshotInfo,
    SnapshotStatus,
)
from screener.services.ports import SnapshotCatalog


class FilesystemSnapshotCatalog:
    """Reads ``<root>/<snapshot_id>/manifest.json``, verifying each snapshot.

    ``data_kind``, ``pit_labels``, ``pit_limitations`` and ``data_through`` are
    optional manifest keys; when absent they stay ``None`` (unknown), they are
    never defaulted. ``adjustment_mode`` is known only when the manifest lists
    exactly one mode. A directory that fails verification, has malformed keys,
    an invalid PIT label combination, or ``PIT_COMPLETE`` next to a limitation
    is listed as invalid (fail closed: such a snapshot is never shown as PIT
    complete).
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
            return _info(path.name, data)
        except (SnapshotError, OSError, ValueError, TypeError, KeyError):
            return self._invalid(path.name)

    @staticmethod
    def _invalid(snapshot_id: str) -> SnapshotInfo:
        return SnapshotInfo(snapshot_id, SnapshotStatus.INVALID, None, None)


def _info(snapshot_id: str, data: dict[str, Any]) -> SnapshotInfo:
    labels, limitations = _pit_labels(data), _text_list(data, "pit_limitations")
    if labels is not None and PitLabel.PIT_COMPLETE in labels and limitations:
        raise ValueError("PIT_COMPLETE with a limitation")
    provider = data.get("provider")
    if provider is not None and not isinstance(provider, dict):
        raise TypeError("provider must be an object")
    provider = provider or {}
    return SnapshotInfo(
        snapshot_id,
        SnapshotStatus.OK,
        _data_kind(data),
        labels,
        snapshot_hash=_text(data, "snapshot_hash"),
        provider_id=_text(provider, "name"),
        provider_version=_text(provider, "version"),
        universe_snapshot_id=_text(data, "universe_snapshot_id"),
        adjustment_mode=_adjustment_mode(data),
        data_through=_date(data, "data_through"),
        pit_limitations=limitations,
        data_quality=_data_quality(data),
    )


def _text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is not None and not isinstance(value, str):
        raise TypeError(f"{key} must be a string")
    return value


def _text_list(data: dict[str, Any], key: str) -> tuple[str, ...] | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TypeError(f"{key} must be a list of strings")
    return tuple(value)


def _date(data: dict[str, Any], key: str) -> date | None:
    value = _text(data, key)
    return None if value is None else date.fromisoformat(value)


def _adjustment_mode(data: dict[str, Any]) -> AdjustmentMode | None:
    modes = _text_list(data, "adjustment_modes")
    if modes is None:
        return None
    parsed = {AdjustmentMode(mode) for mode in modes}
    return parsed.pop() if len(parsed) == 1 else None


def _count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TypeError("count must be a non-negative integer")
    return value


def _data_quality(data: dict[str, Any]) -> DataQualitySummary | None:
    coverage, failed = data.get("coverage"), data.get("failed_symbols")
    if coverage is None or failed is None:
        return None
    if not isinstance(coverage, list) or not isinstance(failed, list):
        raise TypeError("coverage and failed_symbols must be lists")
    return DataQualitySummary(
        symbols=len(coverage),
        failed_symbols=len(failed),
        expected_sessions=sum(_count(row["expected_sessions"]) for row in coverage),
        present_sessions=sum(_count(row["present_sessions"]) for row in coverage),
    )


def _data_kind(manifest: dict[str, object]) -> DataKind | None:
    value = manifest.get("data_kind")
    return None if value is None else DataKind(value)


def _pit_labels(manifest: dict[str, object]) -> tuple[PitLabel, ...] | None:
    value = manifest.get("pit_labels")
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError("pit_labels must be a list")
    labels = tuple(PitLabel(item) for item in value)
    PitLabelSet(labels)  # raises on an invalid combination
    return labels


class SnapshotService:
    def __init__(self, catalog: SnapshotCatalog) -> None:
        self._catalog = catalog

    def list_snapshots(self) -> tuple[SnapshotInfo, ...]:
        return tuple(self._catalog.list())
