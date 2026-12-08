"""Reproducibility check (task 64, ADR-032).

Given a finished run directory (``config.json``, ``manifest.json`` and the
outputs of ADR-025), re-run the experiment into a separate directory through an
injected ``rerun(config, snapshot_dir, out_dir)`` and compare the new file
hashes with the stored ``outputs``. No screener or backtest formula lives here.

Pieces, one job each: ``PreconditionChecker`` (named errors, nothing re-run),
``OutputComparer`` (file hashes), ``FieldComparer`` (manifest fields, ignoring
``non_deterministic_fields``), ``EnvironmentWarner`` (dirty tree, other commit
or ``uv.lock``), ``ReproReport`` (text and JSON rendering) and
``check_reproducibility`` (orchestration). The stored run directory is only read.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from screener.data.snapshot_freeze import MANIFEST_NAME, render_manifest
from screener.data.snapshot_verify import SnapshotVerifyError, VerifyResult, verify
from screener.execution.experiment_manifest import (
    CONFIG_NAME,
    ExperimentManifestError,
    FileStore,
    GitInfoProvider,
    SnapshotManifestReader,
)

REPORT_NAME = "reproducibility_report.json"
REPORT_SCHEMA_VERSION = 1

REPRODUCED = "reproduced"
DIFFERS = "differs"
ERROR = "error"

EXIT_REPRODUCED = 0
EXIT_DIFFERS = 1
EXIT_RERUN_ERROR = 8

# Fields covered by warnings (environment) or by file hashes (outputs, the
# manifest itself), so they are not compared again as manifest fields.
_NOT_COMPARED = frozenset({"outputs", "git_commit_sha", "git_dirty", "uv_lock_sha256"})
_SHA256 = re.compile(r"[0-9a-f]{64}")

Rerun = Callable[[dict[str, Any], Path, Path], None]
MakeTempDir = Callable[[], Path]
VerifySnapshot = Callable[[Path], VerifyResult]


class ReproducibilityError(ValueError):
    """A precondition failed: nothing was re-run. ``exit_code`` is distinct per kind."""

    exit_code = 3


class RunFilesInvalidError(ReproducibilityError):
    """``manifest.json`` or ``config.json`` missing or invalid."""

    exit_code = 3


class OutputMissingError(ReproducibilityError):
    """A file listed in ``outputs`` is missing from the run directory."""

    exit_code = 4


class SnapshotNotFoundError(ReproducibilityError):
    exit_code = 5


class SnapshotVerificationError(ReproducibilityError):
    exit_code = 6


class SnapshotHashMismatchError(ReproducibilityError):
    """The snapshot's hash differs from ``snapshot_hash`` of the manifest."""

    exit_code = 7


class OutDirError(ReproducibilityError):
    """The out directory is unusable (not empty, or inside the run directory)."""

    exit_code = 9


@dataclass(frozen=True)
class FileDifference:
    file: str
    reason: str  # "modified", "missing_in_rerun", "extra_in_rerun"
    stored: str | None
    new: str | None


@dataclass(frozen=True)
class FieldDifference:
    field: str
    stored: Any
    new: Any


@dataclass(frozen=True)
class ReproReport:
    status: str
    snapshot_id: str
    out_dir: Path
    checked_files: tuple[str, ...] = ()
    differences: tuple[FileDifference, ...] = ()
    field_differences: tuple[FieldDifference, ...] = ()
    ignored_fields: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    error: str | None = None

    @property
    def exit_code(self) -> int:
        return {REPRODUCED: EXIT_REPRODUCED, DIFFERS: EXIT_DIFFERS}.get(
            self.status, EXIT_RERUN_ERROR
        )

    def to_dict(self) -> dict[str, Any]:
        """Deterministic content: no paths, no clock."""
        return {
            "schema_version": REPORT_SCHEMA_VERSION,
            "status": self.status,
            "snapshot_id": self.snapshot_id,
            "checked_files": list(self.checked_files),
            "differences": [
                {"file": d.file, "reason": d.reason, "stored": d.stored, "new": d.new}
                for d in self.differences
            ],
            "field_differences": [
                {"field": f.field, "stored": f.stored, "new": f.new}
                for f in self.field_differences
            ],
            "ignored_fields": list(self.ignored_fields),
            "warnings": list(self.warnings),
            "error": self.error,
        }

    def render_json(self) -> str:
        return render_manifest(self.to_dict())

    def render_text(self) -> str:
        lines = [f"status: {self.status}", f"snapshot: {self.snapshot_id}"]
        lines.append(f"checked files: {len(self.checked_files)}")
        for d in self.differences:
            lines.append(
                f"differs: {d.file} ({d.reason}) stored={d.stored} new={d.new}"
            )
        for f in self.field_differences:
            lines.append(f"differs: field {f.field} stored={f.stored!r} new={f.new!r}")
        for name in self.ignored_fields:
            lines.append(f"ignored: {name}")
        for text in self.warnings:
            lines.append(f"warning: {text}")
        if self.error is not None:
            lines.append(f"error: {self.error}")
        lines.append(f"report: {self.out_dir / REPORT_NAME}")
        return "\n".join(lines)


@dataclass(frozen=True)
class StoredRun:
    config: dict[str, Any]
    manifest: dict[str, Any]
    snapshot_dir: Path


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PreconditionChecker:
    """Loads and validates the stored run; raises a named error on the first failure."""

    def __init__(
        self,
        store: FileStore,
        snapshots_root: Path,
        verify_snapshot: VerifySnapshot = verify,
    ) -> None:
        self._store = store
        self._root = snapshots_root
        self._verify = verify_snapshot

    def check(self, run_dir: Path) -> StoredRun:
        config = self._load(run_dir / CONFIG_NAME)
        manifest = self._load(run_dir / MANIFEST_NAME)
        outputs = self._outputs(manifest)
        for name in sorted(outputs):
            if not self._store.exists(run_dir / name):
                raise OutputMissingError(f"output file missing from run dir: {name}")
        snapshot_dir = self._snapshot(manifest)
        return StoredRun(config, manifest, snapshot_dir)

    def _load(self, path: Path) -> dict[str, Any]:
        if not self._store.exists(path):
            raise RunFilesInvalidError(f"{path.name} missing")
        try:
            data = json.loads(self._store.read_bytes(path))
        except ValueError as error:
            raise RunFilesInvalidError(f"{path.name} is not valid JSON") from error
        if not isinstance(data, dict):
            raise RunFilesInvalidError(f"{path.name} is not a JSON object")
        return data

    @staticmethod
    def _outputs(manifest: Mapping[str, Any]) -> dict[str, str]:
        outputs = manifest.get("outputs")
        if not isinstance(outputs, dict) or not outputs:
            raise RunFilesInvalidError("manifest.json: outputs missing or empty")
        for name, digest in outputs.items():
            bad_name = (
                not name
                or name.startswith("/")
                or any(part in ("", ".", "..") for part in name.split("/"))
            )
            if bad_name or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                raise RunFilesInvalidError(f"manifest.json: bad outputs entry {name!r}")
        return outputs

    def _snapshot(self, manifest: Mapping[str, Any]) -> Path:
        snapshot_id = manifest.get("snapshot_id")
        stored_hash = manifest.get("snapshot_hash")
        if not isinstance(snapshot_id, str) or Path(snapshot_id).name != snapshot_id:
            raise RunFilesInvalidError("manifest.json: snapshot_id missing or invalid")
        if snapshot_id in ("", ".", ".."):
            raise RunFilesInvalidError("manifest.json: snapshot_id missing or invalid")
        if not isinstance(stored_hash, str) or not stored_hash:
            raise RunFilesInvalidError("manifest.json: snapshot_hash missing")
        snapshot_dir = self._root / snapshot_id
        if not snapshot_dir.is_dir():
            raise SnapshotNotFoundError(f"snapshot not found: {snapshot_id}")
        try:
            result = self._verify(snapshot_dir)
        except SnapshotVerifyError as error:
            raise SnapshotVerificationError(
                f"snapshot verification failed: {error}"
            ) from error
        if not result.ok:
            raise SnapshotVerificationError(
                f"snapshot verification failed: missing={list(result.missing)} "
                f"extra={list(result.extra)} modified={list(result.modified)} "
                f"hash_matches={result.snapshot_hash_matches}"
            )
        try:
            ids = SnapshotManifestReader(self._store).read(snapshot_dir)
        except ExperimentManifestError as error:
            raise SnapshotVerificationError(str(error)) from error
        if ids.snapshot_hash != stored_hash:
            raise SnapshotHashMismatchError(
                f"snapshot hash {ids.snapshot_hash} differs from "
                f"manifest snapshot_hash {stored_hash}"
            )
        return snapshot_dir


class OutputComparer:
    """Compares stored output hashes with the files the re-run wrote."""

    def __init__(self, store: FileStore) -> None:
        self._store = store

    def compare(self, stored: Mapping[str, str], out_dir: Path) -> list[FileDifference]:
        present = {
            p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()
        } - {MANIFEST_NAME, REPORT_NAME}
        diffs: list[FileDifference] = []
        for name in sorted(set(stored) | present):
            if name not in present:
                diffs.append(
                    FileDifference(name, "missing_in_rerun", stored[name], None)
                )
                continue
            new = _sha256(self._store.read_bytes(out_dir / name))
            if name not in stored:
                diffs.append(FileDifference(name, "extra_in_rerun", None, new))
            elif new != stored[name]:
                diffs.append(FileDifference(name, "modified", stored[name], new))
        return diffs


class FieldComparer:
    """Top-level manifest fields: listed non-deterministic ones are ignored."""

    def __init__(self, store: FileStore) -> None:
        self._store = store

    def ignored(self, manifest: Mapping[str, Any]) -> list[str]:
        names = manifest.get("non_deterministic_fields", [])
        if not isinstance(names, list):
            raise RunFilesInvalidError(
                "manifest.json: non_deterministic_fields invalid"
            )
        shown: list[str] = []
        for name in names:
            value = manifest.get(name)
            if isinstance(value, dict) and value:
                shown.extend(f"{name}.{key}" for key in sorted(value))
            else:
                shown.append(str(name))
        return sorted(shown)

    def compare(
        self, manifest: Mapping[str, Any], out_dir: Path
    ) -> list[FieldDifference]:
        path = out_dir / MANIFEST_NAME
        if not self._store.exists(path):
            return []  # the re-run wrote no manifest: file hashes decide
        try:
            new = json.loads(self._store.read_bytes(path))
        except ValueError:
            new = None
        if not isinstance(new, dict):
            return [FieldDifference(MANIFEST_NAME, "valid JSON object", "unreadable")]
        listed = set(manifest.get("non_deterministic_fields", []))
        skip = _NOT_COMPARED | listed
        names = (set(manifest) | set(new)) - skip - {"non_deterministic_fields"}
        return [
            FieldDifference(n, manifest.get(n), new.get(n))
            for n in sorted(names)
            if manifest.get(n) != new.get(n)
        ]


class EnvironmentWarner:
    """Warnings about the stored run's environment; never change the status."""

    def __init__(self, git: GitInfoProvider, store: FileStore, lock_path: Path) -> None:
        self._git = git
        self._store = store
        self._lock = lock_path

    def warnings(self, manifest: Mapping[str, Any]) -> list[str]:
        found: list[str] = []
        if manifest.get("git_dirty") is True:
            found.append("stored run was made on a dirty git tree")
        try:
            sha = self._git.head_sha()
        except ExperimentManifestError as error:
            found.append(f"current git commit unavailable: {error}")
        else:
            if sha != manifest.get("git_commit_sha"):
                found.append(
                    f"git commit differs: stored {manifest.get('git_commit_sha')} "
                    f"current {sha}"
                )
        if not self._store.exists(self._lock):
            found.append(f"current {self._lock.name} unavailable")
        else:
            lock = _sha256(self._store.read_bytes(self._lock))
            if lock != manifest.get("uv_lock_sha256"):
                found.append(
                    f"uv.lock differs: stored {manifest.get('uv_lock_sha256')} "
                    f"current {lock}"
                )
        return found


def _prepare_out_dir(out_dir: Path, run_dir: Path) -> None:
    resolved, run = out_dir.resolve(), run_dir.resolve()
    if resolved == run or run in resolved.parents or resolved in run.parents:
        raise OutDirError("out dir must be separate from the run dir")
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise OutDirError(f"out dir is not an empty directory: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)


def check_reproducibility(
    run_dir: Path,
    rerun: Rerun,
    *,
    store: FileStore,
    git: GitInfoProvider,
    snapshots_root: Path,
    lock_path: Path,
    out_dir: Path | None = None,
    make_temp_dir: MakeTempDir | None = None,
    verify_snapshot: VerifySnapshot = verify,
) -> ReproReport:
    """Re-run ``run_dir``'s experiment into ``out_dir`` and compare hashes.

    Raises a ``ReproducibilityError`` subclass before any re-run when a
    precondition fails. A raising ``rerun`` gives status ``error``. The report is
    written to ``out_dir/reproducibility_report.json``. ``rerun`` must write every
    output file (including ``config.json``) into ``out_dir``; its ``manifest.json``,
    if any, is used only for the field comparison.
    """
    stored = PreconditionChecker(store, snapshots_root, verify_snapshot).check(run_dir)
    manifest = stored.manifest
    ignored = FieldComparer(store).ignored(manifest)
    if out_dir is None:
        out_dir = (make_temp_dir or _default_temp_dir)()
    _prepare_out_dir(out_dir, run_dir)
    warnings = tuple(EnvironmentWarner(git, store, lock_path).warnings(manifest))
    base = {
        "snapshot_id": manifest["snapshot_id"],
        "out_dir": out_dir,
        "ignored_fields": tuple(ignored),
        "warnings": warnings,
    }
    try:
        rerun(json.loads(json.dumps(stored.config)), stored.snapshot_dir, out_dir)
    except Exception as error:  # noqa: BLE001 - any re-run failure is reported
        report = ReproReport(
            status=ERROR, error=f"{type(error).__name__}: {error}", **base
        )
    else:
        outputs = manifest["outputs"]
        differences = OutputComparer(store).compare(outputs, out_dir)
        fields = FieldComparer(store).compare(manifest, out_dir)
        report = ReproReport(
            status=DIFFERS if differences or fields else REPRODUCED,
            checked_files=tuple(sorted(outputs)),
            differences=tuple(differences),
            field_differences=tuple(fields),
            **base,
        )
    store.write_all({out_dir / REPORT_NAME: report.render_json()})
    return report


def _default_temp_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="screener-repro-"))
