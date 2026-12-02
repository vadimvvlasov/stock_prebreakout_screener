"""Snapshot verify: recompute the checksums of a frozen snapshot and report problems.

``verify`` is a pure, read-only library function (no network, no clock). The hash
rules are the ones of ``snapshot_freeze`` and are reused through ``SnapshotHasher``.
Small classes, one job each: ``SnapshotDirScanner`` (lists files, rejects symlinks),
``ManifestReader`` (strict manifest parsing), ``SnapshotComparer`` (diff of listed
vs actual files and the snapshot hash).

The snapshot hash is recomputed from the manifest ``files`` mapping and compared
with the stored ``snapshot_hash``; listed files are hashed from disk and compared
with their ``files`` entries. Problems are collected, not raised: only unreadable
input (``SnapshotVerifyError``) stops the run.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from screener.data.snapshot_freeze import (
    MANIFEST_NAME,
    SCHEMA_VERSION,
    SnapshotError,
    SnapshotHasher,
)

_SHA256 = re.compile(r"[0-9a-f]{64}")


class SnapshotVerifyError(SnapshotError):
    """The snapshot cannot be verified at all (bad directory or manifest)."""


@dataclass(frozen=True)
class Manifest:
    snapshot_hash: str
    files: Mapping[str, str]


@dataclass(frozen=True)
class VerifyResult:
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    modified: tuple[str, ...]
    stored_snapshot_hash: str
    computed_snapshot_hash: str

    @property
    def snapshot_hash_matches(self) -> bool:
        return self.stored_snapshot_hash == self.computed_snapshot_hash

    @property
    def ok(self) -> bool:
        return (
            not (self.missing or self.extra or self.modified)
            and self.snapshot_hash_matches
        )


class SnapshotDirScanner:
    """Lists regular files under the snapshot dir except the manifest."""

    def scan(self, snapshot_dir: Path) -> list[str]:
        if snapshot_dir.is_symlink() or not snapshot_dir.is_dir():
            raise SnapshotVerifyError(
                f"snapshot dir is missing or not a directory: {snapshot_dir}"
            )
        found: list[str] = []
        for path in sorted(snapshot_dir.rglob("*")):
            relative = path.relative_to(snapshot_dir).as_posix()
            if path.is_symlink():
                raise SnapshotVerifyError(f"snapshot contains a symlink: {relative}")
            if path.is_file():
                if relative != MANIFEST_NAME:
                    found.append(relative)
            elif not path.is_dir():
                raise SnapshotVerifyError(
                    f"snapshot contains a special file: {relative}"
                )
        return found


class ManifestReader:
    """Reads ``manifest.json`` strictly; no default values are assumed."""

    def read(self, snapshot_dir: Path) -> Manifest:
        path = snapshot_dir / MANIFEST_NAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SnapshotVerifyError(
                f"{MANIFEST_NAME} missing or unreadable"
            ) from error
        except ValueError as error:
            raise SnapshotVerifyError(f"{MANIFEST_NAME} is not valid JSON") from error
        if not isinstance(data, dict):
            raise SnapshotVerifyError(f"{MANIFEST_NAME} is not a JSON object")
        version = data.get("schema_version")
        if type(version) is not int or version != SCHEMA_VERSION:
            raise SnapshotVerifyError(
                f"unsupported schema_version: {version!r} (expected {SCHEMA_VERSION})"
            )
        return Manifest(self._hash(data, "snapshot_hash"), self._files(data))

    @staticmethod
    def _hash(data: Mapping[str, object], name: str) -> str:
        value = data.get(name)
        if not isinstance(value, str) or not _SHA256.fullmatch(value):
            raise SnapshotVerifyError(f"{name} missing or malformed")
        return value

    def _files(self, data: Mapping[str, object]) -> dict[str, str]:
        files = data.get("files")
        if not isinstance(files, dict):
            raise SnapshotVerifyError("files missing or not an object")
        for path, digest in files.items():
            self._check_path(path)
            if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                raise SnapshotVerifyError(f"malformed hash for file: {path}")
        return dict(files)

    @staticmethod
    def _check_path(path: str) -> None:
        parts = path.split("/")
        bad = (
            not path
            or path.startswith("/")
            or "\\" in path
            or PurePosixPath(path).is_absolute()
            or any(part in ("", ".", "..") for part in parts)
        )
        if bad:
            raise SnapshotVerifyError(f"malformed file path in files: {path!r}")


class SnapshotComparer:
    def __init__(self, hasher: SnapshotHasher | None = None) -> None:
        self._hasher = hasher or SnapshotHasher()

    def compare(
        self, snapshot_dir: Path, manifest: Manifest, actual: list[str]
    ) -> VerifyResult:
        listed = set(manifest.files)
        present = set(actual)
        missing = sorted(listed - present)
        extra = sorted(present - listed)
        on_disk = self._hasher.file_hashes(snapshot_dir, sorted(listed & present))
        modified = sorted(p for p, h in on_disk.items() if h != manifest.files[p])
        return VerifyResult(
            missing=tuple(missing),
            extra=tuple(extra),
            modified=tuple(modified),
            stored_snapshot_hash=manifest.snapshot_hash,
            computed_snapshot_hash=self._hasher.snapshot_hash(manifest.files),
        )


def verify(snapshot_dir: Path) -> VerifyResult:
    """Verify ``snapshot_dir`` against its manifest. Read-only."""
    actual = SnapshotDirScanner().scan(snapshot_dir)
    manifest = ManifestReader().read(snapshot_dir)
    return SnapshotComparer().compare(snapshot_dir, manifest, actual)
