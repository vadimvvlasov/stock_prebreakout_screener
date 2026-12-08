"""Optuna study scaffolding (task 60, ADR-028). The only module importing optuna.

``run_study`` runs exactly ``n_trials`` sequential trials over a search-space
config, stores the study in a SQLite file inside the run directory, keeps every
trial (failed ones with their error text) and writes ``search_space.json``,
``budget.json`` and ``trials.parquet``, then the manifest through
``write_experiment_files`` (ADR-025). Files are written only after the study
ends.

Market data reaches the objective only through an ``OosHoldoutGuard`` built
from the ``WalkForwardSplit`` (ADR-027); the study never passes
``final_evaluation=True``. Objective, reader, audit sink, clock, git and file
store are injected.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import optuna

from screener.data.oos_audit_log import JsonlAuditSink
from screener.data.snapshot_freeze import render_manifest
from screener.domain.oos_guard import AuditSink, OosHoldoutGuard, RangeReader
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, Fold, WalkForwardSplit
from screener.execution.execution_model import ExecutionModel
from screener.execution.experiment_manifest import (
    FileStore,
    GitInfoProvider,
    write_experiment_files,
)
from screener.execution.search_space import ParamSpec, SearchSpace, parse_search_space
from screener.execution.trials_table import (
    COMPLETE,
    FAIL,
    TRIALS_FILE,
    TrialRecord,
    write_trials,
)

SEARCH_SPACE_FILE = "search_space.json"
BUDGET_FILE = "budget.json"
AUDIT_LOG_FILE = "oos_audit.jsonl"
DIRECTIONS = ("maximize", "minimize")


class StudyExistsError(ValueError):
    """A study with this name already exists in the SQLite file."""


@dataclass(frozen=True)
class TrialInput:
    """What an objective gets: parameters, guarded data, the fold ranges."""

    params: Mapping[str, Any]
    data: OosHoldoutGuard[Any]
    folds: tuple[Fold, ...]


Objective = Callable[[TrialInput], float]


@dataclass(frozen=True)
class ManifestContext:
    """Inputs for ``write_experiment_files`` that the study only passes on."""

    rule_version: str
    model: ExecutionModel
    horizon_weeks: int
    snapshot_dir: Path
    classification_mapping_version: str | None
    pit_labels: PitLabelSet | None
    git: GitInfoProvider
    store: FileStore
    lock_path: Path
    clock: Callable[[], datetime] | None = None


@dataclass(frozen=True)
class BestTrial:
    number: int
    value: float
    params: Mapping[str, Any]


@dataclass(frozen=True)
class StudyResult:
    manifest_path: Path
    best: BestTrial | None

    def describe(self) -> str:
        if self.best is None:
            return "no best trial"
        return (
            f"best trial {self.best.number}: {self.best.value} {dict(self.best.params)}"
        )


def _check_arguments(
    run_dir: Path,
    db_path: Path,
    study_name: str,
    seed: int,
    direction: str,
    n_trials: int,
) -> None:
    if type(n_trials) is not int or n_trials < 1:
        raise ValueError(f"n_trials must be an int >= 1, got {n_trials!r}")
    if type(seed) is not int:
        raise ValueError(f"seed must be an int, got {seed!r}")
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS}, got {direction!r}")
    if not isinstance(study_name, str) or not study_name.strip():
        raise ValueError("study_name must be a non-empty string")
    if not Path(db_path).resolve().is_relative_to(Path(run_dir).resolve()):
        raise ValueError(f"db_path {db_path} must be inside run_dir {run_dir}")


def _suggest(trial: optuna.Trial, spec: ParamSpec) -> Any:
    if spec.type == "int":
        return trial.suggest_int(spec.name, int(spec.low), int(spec.high), log=spec.log)
    if spec.type == "float":
        return trial.suggest_float(spec.name, spec.low, spec.high, log=spec.log)
    return trial.suggest_categorical(spec.name, list(spec.choices))


def _evaluate(
    objective: Objective, trial_input: TrialInput
) -> tuple[float | None, str | None]:
    try:
        raw = objective(trial_input)
        value = float(raw)
    except Exception as error:  # noqa: BLE001 - every failure is kept as a FAIL row
        return None, f"{type(error).__name__}: {error}"
    if not math.isfinite(value):
        return None, f"non-finite objective value: {value}"
    return value, None


def _run_trials(
    study: optuna.Study,
    space: SearchSpace,
    n_trials: int,
    objective: Objective,
    guard: OosHoldoutGuard[Any],
    folds: tuple[Fold, ...],
) -> list[TrialRecord]:
    records: list[TrialRecord] = []
    for _ in range(n_trials):
        trial = study.ask()
        params = {spec.name: _suggest(trial, spec) for spec in space.params}
        value, error = _evaluate(objective, TrialInput(params, guard, folds))
        if value is None:
            trial.set_user_attr("error", error)
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
            records.append(TrialRecord(trial.number, FAIL, None, params, error))
        else:
            study.tell(trial, value)
            records.append(TrialRecord(trial.number, COMPLETE, value, params, None))
    return records


def _best(records: Sequence[TrialRecord], direction: str) -> BestTrial | None:
    done = [r for r in records if r.state == COMPLETE and r.value is not None]
    if not done:
        return None
    pick = max if direction == "maximize" else min
    # min/max return the first of equal values: the lowest trial number wins ties.
    top = pick(done, key=lambda r: r.value)
    return BestTrial(top.number, top.value, dict(top.params))


def _range_json(r: DateRange) -> dict[str, str]:
    return {"start": r.start.isoformat(), "end": r.end.isoformat()}


def _budget(
    study_name: str, seed: int, direction: str, n_trials: int, split: WalkForwardSplit
) -> dict[str, Any]:
    return {
        "study_name": study_name,
        "seed": seed,
        "direction": direction,
        "n_trials": n_trials,
        "oos_range": _range_json(split.oos),
        "folds": [
            {"train": _range_json(f.train), "validation": _range_json(f.validation)}
            for f in split.folds
        ],
    }


def run_study(
    *,
    run_dir: Path,
    db_path: Path,
    study_name: str,
    search_space_path: Path,
    seed: int,
    direction: str,
    n_trials: int,
    objective: Objective,
    split: WalkForwardSplit,
    reader: RangeReader[Any],
    clock: Callable[[], datetime],
    manifest: ManifestContext,
    audit_sink: AuditSink | None = None,
) -> StudyResult:
    """Run the study and write its outputs; raise ``ValueError`` on bad input."""
    run_dir, db_path = Path(run_dir), Path(db_path)
    _check_arguments(run_dir, db_path, study_name, seed, direction, n_trials)
    space_text = Path(search_space_path).read_text(encoding="utf-8")
    space = parse_search_space(space_text)  # validates before any file is created
    run_dir.mkdir(parents=True, exist_ok=True)
    sink = audit_sink or JsonlAuditSink(run_dir / AUDIT_LOG_FILE)
    guard = OosHoldoutGuard.from_split(split, reader, sink, clock)
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    try:
        study = optuna.create_study(
            study_name=study_name,
            storage=f"sqlite:///{db_path.resolve()}",
            sampler=optuna.samplers.TPESampler(seed=seed),
            direction=direction,
            load_if_exists=False,
        )
    except optuna.exceptions.DuplicatedStudyError as error:
        raise StudyExistsError(
            f"study {study_name!r} already exists in {db_path}"
        ) from error
    records = _run_trials(study, space, n_trials, objective, guard, split.folds)
    (run_dir / SEARCH_SPACE_FILE).write_text(space_text, encoding="utf-8")
    budget = _budget(study_name, seed, direction, n_trials, split)
    (run_dir / BUDGET_FILE).write_text(render_manifest(budget), encoding="utf-8")
    write_trials(records, space, run_dir)
    manifest_path = write_experiment_files(
        run_dir,
        parameter_set_id=study_name,
        parameters={s.name: _spec_json(s) for s in space.params},
        rule_version=manifest.rule_version,
        model=manifest.model,
        horizon_weeks=manifest.horizon_weeks,
        snapshot_dir=manifest.snapshot_dir,
        classification_mapping_version=manifest.classification_mapping_version,
        pit_labels=manifest.pit_labels,
        git=manifest.git,
        store=manifest.store,
        lock_path=manifest.lock_path,
        output_names=(SEARCH_SPACE_FILE, BUDGET_FILE, TRIALS_FILE),
        clock=manifest.clock,
        require_trades=False,
    )
    return StudyResult(manifest_path, _best(records, direction))


def _spec_json(spec: ParamSpec) -> dict[str, Any]:
    if spec.type == "categorical":
        return {"type": spec.type, "choices": list(spec.choices or ())}
    return {"type": spec.type, "low": spec.low, "high": spec.high, "log": spec.log}
