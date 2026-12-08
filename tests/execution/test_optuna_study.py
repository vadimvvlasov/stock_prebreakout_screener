import hashlib
import json
from datetime import UTC, date, datetime

import pyarrow.parquet as pq
import pytest

from screener.domain.enums import PitLabel
from screener.domain.oos_guard import OosAccessOutcome
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import (
    DateRange,
    WalkForwardConfig,
    WalkForwardMode,
    split_walk_forward,
)
from screener.execution.execution_model import DEFAULT_EXECUTION_MODEL
from screener.execution.experiment_manifest import LocalFileStore
from screener.execution.optuna_study import (
    ManifestContext,
    StudyExistsError,
    run_study,
)

SPACE = {
    "parameters": [
        {"name": "x", "type": "float", "low": -5.0, "high": 5.0},
        {"name": "n", "type": "int", "low": 0, "high": 10},
        {"name": "kind", "type": "categorical", "choices": ["a", "b"]},
    ]
}
SPLIT = split_walk_forward(
    WalkForwardConfig(
        start=date(2020, 1, 1),
        end=date(2021, 12, 31),
        oos_start=date(2021, 7, 1),
        fold_count=2,
        step_days=30,
        train_days=180,
        validation_days=30,
        gap_days=0,
        mode=WalkForwardMode.EXPANDING,
    )
)


class FakeGit:
    def head_sha(self):
        return "abc123"

    def is_dirty(self):
        return False


def quadratic(ti):
    # Known function: peak 0 at x=2, n=3.
    return -((ti.params["x"] - 2) ** 2) - (ti.params["n"] - 3) ** 2


def clock():
    return datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def env(tmp_path):
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "manifest.json").write_text(
        json.dumps(
            {"snapshot_id": "S1", "snapshot_hash": "H1", "universe_snapshot_id": "U1"}
        )
    )
    (tmp_path / "uv.lock").write_bytes(b"lock")
    (tmp_path / "space.json").write_text(json.dumps(SPACE))
    ctx = ManifestContext(
        rule_version="r1",
        model=DEFAULT_EXECUTION_MODEL,
        horizon_weeks=12,
        snapshot_dir=snap,
        classification_mapping_version="m1",
        pit_labels=PitLabelSet([PitLabel.SURVIVORSHIP_BIASED]),
        git=FakeGit(),
        store=LocalFileStore(),
        lock_path=tmp_path / "uv.lock",
    )
    return tmp_path, ctx


def go(env, objective=quadratic, run="run", **over):
    tmp, ctx = env
    run_dir = tmp / run
    kwargs = {
        "run_dir": run_dir,
        "db_path": run_dir / "study.db",
        "study_name": "s1",
        "search_space_path": tmp / "space.json",
        "seed": 7,
        "direction": "maximize",
        "n_trials": 8,
        "objective": objective,
        "split": SPLIT,
        "reader": lambda rng: rng,
        "clock": clock,
        "manifest": ctx,
        "audit_sink": None,
    }
    kwargs.update(over)
    return run_dir, run_study(**kwargs)


def table(run_dir):
    return pq.read_table(run_dir / "trials.parquet").to_pylist()


def test_run_study_runs_exactly_n_trials_with_expected_columns(env):
    run_dir, _ = go(env)
    rows = table(run_dir)
    assert [r["number"] for r in rows] == list(range(8))
    assert list(rows[0]) == ["number", "state", "value", "x", "n", "kind", "error"]
    assert all(r["state"] == "COMPLETE" and r["error"] is None for r in rows)


def test_run_study_best_is_the_sampled_point_hand_calculation_predicts(env):
    run_dir, result = go(env)
    rows = table(run_dir)
    # value = -(x-2)^2 - (n-3)^2, recomputed by hand per row; best is the max.
    for r in rows:
        assert r["value"] == pytest.approx(-((r["x"] - 2) ** 2) - (r["n"] - 3) ** 2)
    best_row = max(rows, key=lambda r: r["value"])
    assert result.best.number == best_row["number"]
    assert result.best.params == {
        "x": best_row["x"],
        "n": best_row["n"],
        "kind": best_row["kind"],
    }


def test_run_study_minimize_picks_lowest(env):
    run_dir, result = go(env, direction="minimize")
    assert result.best.value == min(r["value"] for r in table(run_dir))


def test_run_study_same_inputs_give_byte_identical_outputs(env):
    a, _ = go(env, run="a", db_path=env[0] / "a" / "study.db")
    b, _ = go(env, run="b", db_path=env[0] / "b" / "study.db")
    for name in ("search_space.json", "budget.json", "trials.parquet"):
        assert (a / name).read_bytes() == (b / name).read_bytes()


def test_run_study_different_seed_gives_different_trials(env):
    a, _ = go(env, run="a", db_path=env[0] / "a" / "study.db")
    b, _ = go(env, run="b", db_path=env[0] / "b" / "study.db", seed=8)
    assert table(a) != table(b)


def test_run_study_uses_only_parameters_in_file(env):
    run_dir, result = go(env)
    assert set(result.best.params) == {"x", "n", "kind"}
    assert (run_dir / "search_space.json").read_text() == (
        env[0] / "space.json"
    ).read_text()


def test_run_study_existing_study_name_raises_and_old_trials_untouched(env):
    run_dir, _ = go(env)
    before = (run_dir / "trials.parquet").read_bytes()
    with pytest.raises(StudyExistsError, match="s1"):
        go(env)
    assert (run_dir / "trials.parquet").read_bytes() == before


@pytest.mark.parametrize("n", [0, -1, 2.0, "3", True, None])
def test_run_study_bad_n_trials_raises_and_creates_nothing(env, n):
    with pytest.raises(ValueError, match="n_trials"):
        go(env, n_trials=n)
    assert not (env[0] / "run").exists()


@pytest.mark.parametrize(
    ("over", "fragment"),
    [
        ({"direction": "up"}, "direction"),
        ({"seed": None}, "seed"),
        ({"seed": 1.5}, "seed"),
        ({"study_name": " "}, "study_name"),
    ],
)
def test_run_study_bad_arguments_raise_and_create_nothing(env, over, fragment):
    with pytest.raises(ValueError, match=fragment):
        go(env, **over)
    assert not (env[0] / "run").exists()


def test_run_study_db_outside_run_dir_raises(env):
    with pytest.raises(ValueError, match="inside run_dir"):
        go(env, db_path=env[0] / "elsewhere.db")


def test_run_study_invalid_space_raises_and_creates_no_files(env):
    (env[0] / "space.json").write_text(
        json.dumps({"parameters": [{"name": "x", "type": "int", "low": 5, "high": 1}]})
    )
    with pytest.raises(ValueError, match="'x': low 5 > high 1"):
        go(env)
    assert not (env[0] / "run").exists()


def test_run_study_failing_trials_are_kept_and_study_continues(env):
    def flaky(ti):
        if ti.params["n"] % 2 == 0:
            raise RuntimeError(f"boom {ti.params['n']}")
        return float(ti.params["n"])

    run_dir, result = go(env, objective=flaky, n_trials=10)
    rows = table(run_dir)
    assert len(rows) == 10
    for r in rows:
        if r["n"] % 2 == 0:
            assert r["state"] == "FAIL" and r["value"] is None
            assert r["error"] == f"RuntimeError: boom {r['n']}"
        else:
            assert r["state"] == "COMPLETE" and r["value"] == float(r["n"])
    assert any(r["state"] == "COMPLETE" for r in rows)
    assert result.best is not None and result.best.value % 2 == 1


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_run_study_non_finite_value_is_failed_never_best(env, bad):
    def objective(ti):
        return bad if ti.params["n"] >= 5 else float(ti.params["n"])

    run_dir, result = go(env, objective=objective, n_trials=12)
    rows = table(run_dir)
    failed = [r for r in rows if r["n"] >= 5]
    assert failed and all(r["state"] == "FAIL" for r in failed)
    assert all("non-finite" in r["error"] for r in failed)
    assert result.best.value < 5


def test_run_study_all_trials_failed_reports_no_best_and_writes_files(env):
    def always(ti):
        raise ValueError("nope")

    run_dir, result = go(env, objective=always, n_trials=3)
    assert result.best is None and result.describe() == "no best trial"
    assert [r["state"] for r in table(run_dir)] == ["FAIL"] * 3
    assert (run_dir / "manifest.json").is_file()


def test_run_study_manifest_lists_three_outputs_with_sha256(env):
    run_dir, result = go(env)
    manifest = json.loads(result.manifest_path.read_text())
    for name in ("search_space.json", "budget.json", "trials.parquet"):
        assert (
            manifest["outputs"][name]
            == hashlib.sha256((run_dir / name).read_bytes()).hexdigest()
        )
    assert (run_dir / "config.json").is_file()
    assert "trades.parquet" not in manifest["outputs"]


def test_run_study_budget_records_settings_oos_and_fold_ranges(env):
    run_dir, _ = go(env)
    budget = json.loads((run_dir / "budget.json").read_text())
    assert budget["n_trials"] == 8 and budget["seed"] == 7
    assert budget["direction"] == "maximize" and budget["study_name"] == "s1"
    assert budget["oos_range"] == {"start": "2021-07-01", "end": "2021-12-31"}
    assert len(budget["folds"]) == 2
    # 180 inclusive days from 2020-01-01 (leap year): Jan 1 + 179 days = Jun 28.
    assert budget["folds"][0]["train"] == {"start": "2020-01-01", "end": "2020-06-28"}


def test_run_study_failure_before_end_leaves_no_manifest(env):
    def stop(ti):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        go(env, objective=stop)
    assert not (env[0] / "run" / "manifest.json").exists()
    assert not (env[0] / "run" / "trials.parquet").exists()


def test_run_study_objective_reading_oos_fails_trial_and_logs_one_blocked(env):
    records = []
    reads = []

    def reader(rng):
        reads.append(rng)
        return rng

    def peek(ti):
        ti.data.read(ti.folds[0].train)
        ti.data.read(DateRange(date(2021, 6, 1), date(2021, 7, 1)))
        return 1.0

    run_dir, result = go(
        env, objective=peek, n_trials=1, reader=reader, audit_sink=records.append
    )
    (row,) = table(run_dir)
    assert row["state"] == "FAIL" and "OosHoldoutViolation" in row["error"]
    assert [r.outcome for r in records] == [OosAccessOutcome.BLOCKED]
    assert reads == [SPLIT.folds[0].train]
    assert result.best is None


def test_run_study_normal_run_writes_no_final_evaluation_record(env):
    records = []

    def reads_folds(ti):
        for fold in ti.folds:
            ti.data.read(fold.train)
            ti.data.read(fold.validation)
        return 1.0

    go(env, objective=reads_folds, audit_sink=records.append)
    assert records == []


def test_run_study_default_audit_log_is_inside_run_dir(env):
    def peek(ti):
        ti.data.read(SPLIT.oos)
        return 1.0

    run_dir, _ = go(env, objective=peek, n_trials=1)
    (line,) = (run_dir / "oos_audit.jsonl").read_text().splitlines()
    assert json.loads(line)["outcome"] == "blocked"
