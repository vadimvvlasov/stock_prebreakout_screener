"""Snapshot freeze: copy a build directory into an immutable, checksummed snapshot.

``freeze`` is a library function. The clock and all metadata are injected; nothing
reads the time, the network or ``data/`` on its own. Small classes, one job each:
``BuildDirScanner`` (finds the files, rejects bad input), ``SnapshotHasher``
(SHA-256 of files and the snapshot hash), ``QualityReportReader`` (coverage and
failed symbols), ``ManifestBuilder`` (manifest dict), ``SnapshotWriter`` (staging
copy and atomic rename), ``ManifestRenderer`` (stable JSON text).

Layout: ``<snapshots_root>/<snapshot_id>/`` holds every regular file of the build
directory (byte-identical, same relative paths with ``/``) plus ``manifest.json``.
The manifest is not listed in ``files``.

Snapshot hash (the contract task 22 recomputes): take ``files`` (relative path ->
SHA-256 hex), sort by path (plain string order), build one line ``<path>:<sha256>``
plus ``"\\n"`` per file, SHA-256 the UTF-8 bytes of the concatenation. It does not
depend on ``created_at`` or copy order.

Snapshot id: ``YYYYMMDDTHHMMSSZ`` (UTC creation time, whole seconds) followed by
the first 8 hex chars of the snapshot hash, e.g. ``20240102T030405Z1a2b3c4d``.

``manifest.json``, ``schema_version`` 1:

- ``schema_version`` (int): ``1``.
- ``snapshot_id`` (str), ``snapshot_hash`` (str, SHA-256 hex).
- ``created_at`` (str): UTC ISO 8601 from the injected clock, whole seconds.
- ``provider`` (object): ``name``, ``version`` (str).
- ``source_urls`` (list of object): ``url``, ``retrieved_at`` (str), in the given
  order.
- ``universe_snapshot_id`` (str).
- ``adjustment_modes`` (list of str): ``AdjustmentMode`` values, given order.
- ``calendar_source`` (object): ``CalendarSource.as_dict()``.
- ``normalization_version`` (str).
- ``coverage`` (list of object, as in ``quality_report.json`` ``tickers``):
  ``symbol``, ``first_date``, ``last_date``, ``expected_sessions``,
  ``present_sessions``.
- ``failed_symbols`` (list of object): the ``failed_tickers`` of
  ``quality_report.json`` (``symbol``, ``reason``, ``error``, ``attempts``,
  ``logged_at``), never dropped.
- ``files`` (object): relative path -> SHA-256 hex of every copied file.

Output is deterministic: sorted keys, ``indent=2``, trailing newline, no NaN.
Any error before the final rename leaves nothing at the snapshot id.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from screener.calendars.protocol import CalendarSource
from screener.domain.enums import AdjustmentMode

SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"
QUALITY_REPORT_NAME = "quality_report.json"
HASH_PREFIX_LENGTH = 8
STAGING_PREFIX = ".staging-"

Clock = Callable[[], datetime]
CopyFile = Callable[[Path, Path], object]
Manifest = dict[str, Any]


class SnapshotError(ValueError):
    """Base class for explicit snapshot errors."""


class SnapshotExistsError(SnapshotError):
    def __init__(self, snapshot_id: str) -> None:
        super().__init__(f"snapshot {snapshot_id!r} already exists")


class MissingMetadataError(SnapshotError):
    def __init__(self, name: str) -> None:
        super().__init__(f"required metadata missing or empty: {name}")


class BuildDirError(SnapshotError):
    pass


class QualityReportError(SnapshotError):
    pass


class NaiveClockError(SnapshotError):
    def __init__(self) -> None:
        super().__init__("clock must return a timezone-aware datetime")


@dataclass(frozen=True)
class SourceUrl:
    url: str
    retrieved_at: str


@dataclass(frozen=True)
class SnapshotMetadata:
    """Everything the freeze cannot derive. No defaults are invented."""

    provider_name: str
    provider_version: str
    source_urls: Sequence[SourceUrl]
    universe_snapshot_id: str
    adjustment_modes: Sequence[AdjustmentMode]
    calendar_source: CalendarSource
    normalization_version: str

    def validate(self) -> None:
        required = {
            "provider_name": self.provider_name,
            "provider_version": self.provider_version,
            "universe_snapshot_id": self.universe_snapshot_id,
            "adjustment_modes": self.adjustment_modes,
            "calendar_source": self.calendar_source,
            "normalization_version": self.normalization_version,
        }
        for name, value in required.items():
            blank = isinstance(value, str) and not value.strip()
            if value is None or blank or (isinstance(value, Sequence) and not value):
                raise MissingMetadataError(name)
        for mode in self.adjustment_modes:
            AdjustmentMode(mode)


@dataclass(frozen=True)
class QualitySummary:
    coverage: list[Manifest]
    failed_symbols: list[Manifest]


class BuildDirScanner:
    """Lists regular files under the build dir; rejects missing, empty, symlinks."""

    def scan(self, build_dir: Path) -> list[str]:
        if build_dir.is_symlink() or not build_dir.is_dir():
            raise BuildDirError(f"build dir is missing or not a directory: {build_dir}")
        found: list[str] = []
        for path in sorted(build_dir.rglob("*")):
            relative = path.relative_to(build_dir).as_posix()
            if path.is_symlink():
                raise BuildDirError(f"build dir contains a symlink: {relative}")
            if path.is_file():
                found.append(relative)
            elif not path.is_dir():
                raise BuildDirError(f"build dir contains a special file: {relative}")
        if not found:
            raise BuildDirError(f"build dir has no files: {build_dir}")
        return found


class SnapshotHasher:
    CHUNK = 1 << 20

    def file_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(self.CHUNK):
                digest.update(chunk)
        return digest.hexdigest()

    def file_hashes(self, root: Path, relative_paths: Sequence[str]) -> dict[str, str]:
        return {rel: self.file_hash(root / rel) for rel in relative_paths}

    @staticmethod
    def snapshot_hash(files: Mapping[str, str]) -> str:
        text = "".join(f"{path}:{files[path]}\n" for path in sorted(files))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


class QualityReportReader:
    COVERAGE_KEYS = (
        "symbol",
        "first_date",
        "last_date",
        "expected_sessions",
        "present_sessions",
    )

    def read(self, build_dir: Path) -> QualitySummary:
        path = build_dir / QUALITY_REPORT_NAME
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            tickers = report["tickers"]
            failed = report["failed_tickers"]
            coverage = [{k: t[k] for k in self.COVERAGE_KEYS} for t in tickers]
            failed_symbols = [dict(item) for item in failed]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise QualityReportError(
                f"{QUALITY_REPORT_NAME} missing or unreadable: {error!r}"
            ) from error
        return QualitySummary(coverage, failed_symbols)


class ManifestBuilder:
    def build(
        self,
        snapshot_id: str,
        snapshot_hash: str,
        created_at: datetime,
        metadata: SnapshotMetadata,
        quality: QualitySummary,
        files: Mapping[str, str],
    ) -> Manifest:
        return {
            "schema_version": SCHEMA_VERSION,
            "snapshot_id": snapshot_id,
            "snapshot_hash": snapshot_hash,
            "created_at": created_at.isoformat(),
            "provider": {
                "name": metadata.provider_name,
                "version": metadata.provider_version,
            },
            "source_urls": [
                {"url": s.url, "retrieved_at": s.retrieved_at}
                for s in metadata.source_urls
            ],
            "universe_snapshot_id": metadata.universe_snapshot_id,
            "adjustment_modes": [
                AdjustmentMode(m).value for m in metadata.adjustment_modes
            ],
            "calendar_source": metadata.calendar_source.as_dict(),
            "normalization_version": metadata.normalization_version,
            "coverage": quality.coverage,
            "failed_symbols": quality.failed_symbols,
            "files": dict(files),
        }


def render_manifest(manifest: Mapping[str, Any]) -> str:
    """Stable JSON text: sorted keys, ``indent=2``, trailing newline, no NaN."""
    return json.dumps(manifest, indent=2, sort_keys=True, allow_nan=False) + "\n"


class SnapshotWriter:
    """Copies into a staging dir under the root, then renames it into place."""

    def __init__(self, copy_file: CopyFile = shutil.copyfile) -> None:
        self._copy_file = copy_file

    def stage(self, build_dir: Path, relative_paths: Sequence[str], root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=root, prefix=STAGING_PREFIX))
        try:
            for rel in relative_paths:
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                self._copy_file(build_dir / rel, target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return staging

    @staticmethod
    def discard(staging: Path) -> None:
        shutil.rmtree(staging, ignore_errors=True)

    @staticmethod
    def publish(staging: Path, manifest_text: str, final: Path) -> None:
        if final.exists():
            raise SnapshotExistsError(final.name)
        (staging / MANIFEST_NAME).write_text(manifest_text, encoding="utf-8")
        try:
            os.rename(staging, final)
        except OSError as error:
            if final.exists():
                raise SnapshotExistsError(final.name) from error
            raise


def _creation_time(clock: Clock) -> datetime:
    moment = clock()
    if moment.tzinfo is None:
        raise NaiveClockError()
    return moment.astimezone(UTC).replace(microsecond=0)


def make_snapshot_id(created_at: datetime, snapshot_hash: str) -> str:
    return created_at.strftime("%Y%m%dT%H%M%SZ") + snapshot_hash[:HASH_PREFIX_LENGTH]


def freeze(
    build_dir: Path,
    snapshots_root: Path,
    metadata: SnapshotMetadata,
    clock: Clock,
    writer: SnapshotWriter | None = None,
) -> Path:
    """Freeze ``build_dir`` into ``<snapshots_root>/<snapshot_id>/``; return it."""
    metadata.validate()
    created_at = _creation_time(clock)
    relative_paths = BuildDirScanner().scan(build_dir)
    quality = QualityReportReader().read(build_dir)
    writer = writer or SnapshotWriter()
    staging = writer.stage(build_dir, relative_paths, snapshots_root)
    try:
        hasher = SnapshotHasher()
        files = hasher.file_hashes(staging, relative_paths)
        snapshot_hash = hasher.snapshot_hash(files)
        snapshot_id = make_snapshot_id(created_at, snapshot_hash)
        manifest = ManifestBuilder().build(
            snapshot_id, snapshot_hash, created_at, metadata, quality, files
        )
        final = snapshots_root / snapshot_id
        writer.publish(staging, render_manifest(manifest), final)
    except BaseException:
        writer.discard(staging)
        raise
    return final
