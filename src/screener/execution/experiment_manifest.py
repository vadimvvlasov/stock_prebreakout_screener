"""Experiment manifest writer (task 56, ADR-025).

Writes ``config.json`` and ``manifest.json`` next to ``trades.parquet`` so a run
can be reproduced and its outputs verified by hash. One job per piece:
``GitInfoProvider`` (commit SHA, dirty flag; ``SubprocessGit`` is the real one),
``FileStore`` (reads and atomic writes; ``LocalFileStore`` is the real one),
``SnapshotManifestReader`` (ids from the frozen snapshot's own manifest),
``build_config`` / ``build_manifest`` (pure dicts) and ``write_experiment_files``
(orchestration). Hashing and JSON rendering are reused from ``snapshot_freeze``.
Nothing is defaulted: missing or empty input raises ``ExperimentManifestError``.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from screener.data.snapshot_freeze import MANIFEST_NAME, render_manifest
from screener.domain.pit import PitLabelSet
from screener.execution.execution_model import ExecutionModel

SCHEMA_VERSION = 1
CONFIG_NAME = "config.json"
TRADES_NAME = "trades.parquet"
LOCK_NAME = "uv.lock"
NON_DETERMINISTIC_KEY = "non_deterministic"

Clock = Callable[[], datetime]


class ExperimentManifestError(ValueError):
    """Explicit failure: nothing is written."""


class GitInfoProvider(Protocol):
    def head_sha(self) -> str: ...

    def is_dirty(self) -> bool: ...


class FileStore(Protocol):
    def exists(self, path: Path) -> bool: ...

    def read_bytes(self, path: Path) -> bytes: ...

    def write_all(self, files: Mapping[Path, str]) -> None:
        """Write every file or none (temp files, then rename)."""
        ...


class SubprocessGit:
    """Git via the ``git`` executable, run in ``cwd``."""

    def __init__(self, cwd: Path) -> None:
        self._cwd = cwd

    def _run(self, *args: str) -> str:
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=self._cwd,
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise ExperimentManifestError(f"git failed: {error!r}") from error
        return done.stdout

    def head_sha(self) -> str:
        return self._run("rev-parse", "HEAD").strip()

    def is_dirty(self) -> bool:
        return bool(self._run("status", "--porcelain").strip())


class LocalFileStore:
    def exists(self, path: Path) -> bool:
        return path.is_file()

    def read_bytes(self, path: Path) -> bytes:
        return path.read_bytes()

    def write_all(self, files: Mapping[Path, str]) -> None:
        temps: dict[Path, Path] = {}
        placed: list[Path] = []
        try:
            for path, text in files.items():
                temp = path.with_name(f".{path.name}.tmp")
                temp.write_text(text, encoding="utf-8")
                temps[temp] = path
            for temp, path in temps.items():
                os.replace(temp, path)
                placed.append(path)
        except BaseException:
            for path in placed:
                path.unlink(missing_ok=True)
            raise
        finally:
            for temp in temps:
                temp.unlink(missing_ok=True)


@dataclass(frozen=True)
class SnapshotIds:
    snapshot_id: str
    snapshot_hash: str
    universe_snapshot_id: str


class SnapshotManifestReader:
    KEYS = ("snapshot_id", "snapshot_hash", "universe_snapshot_id")

    def __init__(self, store: FileStore) -> None:
        self._store = store

    def read(self, snapshot_dir: Path) -> SnapshotIds:
        path = snapshot_dir / MANIFEST_NAME
        if not self._store.exists(path):
            raise ExperimentManifestError(f"snapshot manifest missing: {path.name}")
        try:
            data = json.loads(self._store.read_bytes(path))
            values = [data[k] for k in self.KEYS]
        except (ValueError, KeyError, TypeError) as error:
            raise ExperimentManifestError(
                f"snapshot manifest unreadable: {error!r}"
            ) from error
        for key, value in zip(self.KEYS, values, strict=True):
            _require_text(key, value)
        return SnapshotIds(*values)


def _require_text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExperimentManifestError(f"{name} must be a non-empty string")
    return value


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_config(
    *,
    parameter_set_id: str,
    parameters: Mapping[str, Any],
    rule_version: str,
    model: ExecutionModel,
    horizon_weeks: int,
) -> dict[str, Any]:
    if not parameters:
        raise ExperimentManifestError("parameters must not be empty")
    return {
        "schema_version": SCHEMA_VERSION,
        "parameter_set_id": _require_text("parameter_set_id", parameter_set_id),
        "parameters": dict(parameters),
        "rule_version": _require_text("rule_version", rule_version),
        "execution_model": {
            "version": model.version,
            "slippage_bps": model.slippage_bps,
            "commission_bps": model.commission_bps,
        },
        "horizon_weeks": horizon_weeks,
    }


def write_experiment_files(
    run_dir: Path,
    *,
    parameter_set_id: str,
    parameters: Mapping[str, Any],
    rule_version: str,
    model: ExecutionModel,
    horizon_weeks: int,
    snapshot_dir: Path,
    classification_mapping_version: str | None,
    pit_labels: PitLabelSet | None,
    git: GitInfoProvider,
    store: FileStore,
    lock_path: Path,
    output_names: Sequence[str] = (TRADES_NAME,),
    clock: Clock | None = None,
    require_trades: bool = True,
) -> Path:
    """Write ``config.json`` and ``manifest.json`` into ``run_dir``; return manifest path.

    ``output_names`` are files already in ``run_dir`` to hash (must include
    ``trades.parquet`` unless ``require_trades=False``, for runs that produce no
    trades such as the Optuna study). ``clock`` adds a
    ``non_deterministic.created_at`` field.
    """
    mapping_version = _require_text(
        "classification_mapping_version", classification_mapping_version
    )
    if pit_labels is None:
        raise ExperimentManifestError("pit_labels must be supplied")
    if require_trades and TRADES_NAME not in output_names:
        raise ExperimentManifestError(f"{TRADES_NAME} must be among output_names")
    config = build_config(
        parameter_set_id=parameter_set_id,
        parameters=parameters,
        rule_version=rule_version,
        model=model,
        horizon_weeks=horizon_weeks,
    )
    ids = SnapshotManifestReader(store).read(snapshot_dir)
    if not store.exists(lock_path):
        raise ExperimentManifestError(f"{LOCK_NAME} missing: {lock_path.name}")
    lock_hash = _sha256(store.read_bytes(lock_path))
    outputs: dict[str, str] = {}
    for name in sorted(set(output_names)):
        if name in (CONFIG_NAME, MANIFEST_NAME):
            raise ExperimentManifestError(f"{name} cannot be an extra output")
        if not store.exists(run_dir / name):
            raise ExperimentManifestError(f"output file missing: {name}")
        outputs[name] = _sha256(store.read_bytes(run_dir / name))
    config_text = render_manifest(config)
    outputs[CONFIG_NAME] = _sha256(config_text.encode("utf-8"))
    sha = _require_text("git commit sha", git.head_sha())
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "rule_version": config["rule_version"],
        "git_commit_sha": sha,
        "git_dirty": git.is_dirty(),
        "snapshot_id": ids.snapshot_id,
        "snapshot_hash": ids.snapshot_hash,
        "universe_snapshot_id": ids.universe_snapshot_id,
        "classification_mapping_version": mapping_version,
        "execution_model": config["execution_model"],
        "uv_lock_sha256": lock_hash,
        "pit_labels": [label.name for label in pit_labels],
        "outputs": outputs,
        "non_deterministic_fields": [],
    }
    if clock is not None:
        now = clock()
        if now.tzinfo is None:
            raise ExperimentManifestError("clock must return an aware datetime")
        manifest[NON_DETERMINISTIC_KEY] = {"created_at": now.isoformat()}
        manifest["non_deterministic_fields"] = [NON_DETERMINISTIC_KEY]
    manifest_path = run_dir / MANIFEST_NAME
    store.write_all(
        {run_dir / CONFIG_NAME: config_text, manifest_path: render_manifest(manifest)}
    )
    return manifest_path
