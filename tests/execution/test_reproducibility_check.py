"""Tests for the reproducibility check (task 64, ADR-032).

Synthetic data (synthetic=True): the run is the backtest runner on the
``tests/state_panels.py`` panel (AAA breaks out and is confirmed, see
``tests/execution/test_backtest_runner.py``), so ``trades.parquet`` has one row.
The snapshot is a tiny hand-made directory: one file ``a.txt`` with a manifest
whose hashes are computed with the snapshot rules.

Expected outcomes are by construction: an identical re-run writes the same bytes
(status reproduced); a re-run with ``parameter_set_id`` changed writes a
different ``trades.parquet`` row and a different ``config.json`` (both listed).
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime

import pytest

from screener.cli import main, make_backtest_reproduce_registrar
from screener.data.snapshot_freeze import SnapshotHasher, render_manifest
from screener.domain.enums import PitLabel
from screener.domain.pit import PitLabelSet
from screener.execution import reproducibility_check as rc
from screener.execution.backtest_runner import run_backtest
from screener.execution.execution_model import DEFAULT_EXECUTION_MODEL
from screener.execution.experiment_manifest import (
    ExperimentManifestError,
    LocalFileStore,
    write_experiment_files,
)
from tests.state_panels import (
    FakeWeekSource,
    RecordingCorrections,
    RecordingOutperformance,
    breakout_closes,
    flat_closes,
    panels,
)

SYNTHETIC = True
VOLUMES = {"AAA": {15: 10_000_000.0}}


class FakeGit:
    def __init__(self, sha="sha1", dirty=False):
        self.sha, self.dirty = sha, dirty

    def head_sha(self):
        return self.sha

    def is_dirty(self):
        return self.dirty


class BrokenGit(FakeGit):
    def head_sha(self):
        raise ExperimentManifestError("no git")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot_files_hash(files):
    return SnapshotHasher.snapshot_hash(files)


def backtest_rerun(config, snapshot_dir, out_dir, *, created_at=None):
    """Deterministic re-run: backtest on the synthetic panel plus config.json."""
    weekly, daily = panels(
        {"AAA": breakout_closes(), "BBB": flat_closes()}, volumes=VOLUMES
    )
    run_backtest(
        weekly,
        daily,
        FakeWeekSource(weekly.tickers),
        out_dir,
        snapshot_id="S1",
        parameter_set_id=config["parameter_set_id"],
        rule_version=config["rule_version"],
        outperformance=RecordingOutperformance(),
        corrections=RecordingCorrections(),
    )
    (out_dir / "config.json").write_text(render_manifest(config), encoding="utf-8")


def altered_rerun(config, snapshot_dir, out_dir):
    backtest_rerun({**config, "parameter_set_id": "p-other"}, snapshot_dir, out_dir)


class Env:
    def __init__(self, tmp_path):
        self.root = tmp_path
        self.snaps = tmp_path / "snapshots"
        snap = self.snaps / "S1"
        snap.mkdir(parents=True)
        (snap / "a.txt").write_text("data")
        files = {"a.txt": sha(b"data")}
        (snap / "manifest.json").write_text(
            render_manifest(
                {
                    "schema_version": 1,
                    "snapshot_id": "S1",
                    "snapshot_hash": snapshot_files_hash(files),
                    "universe_snapshot_id": "U1",
                    "files": files,
                }
            )
        )
        self.snap = snap
        self.lock = tmp_path / "uv.lock"
        self.lock.write_bytes(b"lock")
        self.run = tmp_path / "run"
        self.run.mkdir()
        config = {"a": 1}
        # original run: same code path as the re-run, then the manifest (ADR-025)
        backtest_rerun({"parameter_set_id": "p1", "rule_version": "r1"}, snap, self.run)
        write_experiment_files(
            self.run,
            parameter_set_id="p1",
            parameters=config,
            rule_version="r1",
            model=DEFAULT_EXECUTION_MODEL,
            horizon_weeks=12,
            snapshot_dir=snap,
            classification_mapping_version="m1",
            pit_labels=PitLabelSet([PitLabel.SURVIVORSHIP_BIASED]),
            git=FakeGit(),
            store=LocalFileStore(),
            lock_path=self.lock,
            clock=lambda: datetime(2024, 1, 1, tzinfo=UTC),
        )

    def stored_config(self):
        return json.loads((self.run / "config.json").read_text())

    def manifest(self):
        return json.loads((self.run / "manifest.json").read_text())

    def write_manifest(self, **changes):
        data = self.manifest() | changes
        (self.run / "manifest.json").write_text(render_manifest(data))

    def check(self, rerun=None, **kw):
        kwargs = {
            "store": LocalFileStore(),
            "git": FakeGit(),
            "snapshots_root": self.snaps,
            "lock_path": self.lock,
            "out_dir": self.root / "out",
        }
        return rc.check_reproducibility(
            self.run, rerun or self.faithful_rerun, **(kwargs | kw)
        )

    def faithful_rerun(self, config, snapshot_dir, out_dir):
        backtest_rerun(config | {"parameter_set_id": "p1"}, snapshot_dir, out_dir)
        # a faithful re-run of the stored config; parameters are inside config.json
        (out_dir / "config.json").write_bytes((self.run / "config.json").read_bytes())

    def tree_hashes(self):
        return {
            p.name: sha(p.read_bytes())
            for p in sorted(self.run.iterdir())
            if p.is_file()
        }


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_identical_rerun_is_reproduced_with_exit_zero(env):
    report = env.check()
    assert report.status == "reproduced"
    assert report.exit_code == 0
    assert report.differences == ()
    assert report.checked_files == ("config.json", "trades.parquet")


def test_rerun_with_changed_parameter_differs_and_lists_trades_and_config(env):
    def rerun(config, snapshot_dir, out_dir):
        backtest_rerun({**config, "parameter_set_id": "p-other"}, snapshot_dir, out_dir)

    report = env.check(rerun)
    stored = env.manifest()["outputs"]
    assert report.status == "differs"
    assert report.exit_code == 1
    assert [d.file for d in report.differences] == ["config.json", "trades.parquet"]
    trades = report.differences[1]
    assert trades.stored == stored["trades.parquet"]
    assert trades.new == sha((env.root / "out" / "trades.parquet").read_bytes())
    assert trades.new != trades.stored


def test_listed_non_deterministic_field_is_ignored_and_shown(env):
    def rerun(config, snapshot_dir, out_dir):
        env.faithful_rerun(config, snapshot_dir, out_dir)
        new = env.manifest()
        new["non_deterministic"] = {"created_at": "2030-01-01T00:00:00+00:00"}
        (out_dir / "manifest.json").write_text(render_manifest(new))

    report = env.check(rerun)
    assert report.status == "reproduced"
    assert report.ignored_fields == ("non_deterministic.created_at",)
    assert "ignored: non_deterministic.created_at" in report.render_text()


def test_unlisted_differing_field_is_a_failure(env):
    def rerun(config, snapshot_dir, out_dir):
        env.faithful_rerun(config, snapshot_dir, out_dir)
        new = env.manifest()
        new["classification_mapping_version"] = "m2"
        (out_dir / "manifest.json").write_text(render_manifest(new))

    report = env.check(rerun)
    assert report.status == "differs"
    assert [(f.field, f.stored, f.new) for f in report.field_differences] == [
        ("classification_mapping_version", "m1", "m2")
    ]


def test_stored_run_dir_is_byte_identical_after_check(env):
    before = env.tree_hashes()
    env.check(altered_rerun)
    assert env.tree_hashes() == before


def test_rerun_writes_only_into_out_dir_and_report_is_there(env):
    seen = []

    def rerun(config, snapshot_dir, out_dir):
        seen.append((snapshot_dir, out_dir))
        env.faithful_rerun(config, snapshot_dir, out_dir)

    env.check(rerun)
    assert seen == [(env.snap, env.root / "out")]
    assert (env.root / "out" / "reproducibility_report.json").is_file()


def test_default_out_dir_is_a_fresh_temp_dir(env):
    fresh = env.root / "made"
    report = env.check(out_dir=None, make_temp_dir=lambda: fresh)
    assert report.out_dir == fresh
    assert (fresh / "reproducibility_report.json").is_file()


@pytest.mark.parametrize("which", ["manifest.json", "config.json"])
def test_missing_run_file_raises_named_error_without_rerun(env, which):
    (env.run / which).unlink()
    calls = []
    with pytest.raises(rc.RunFilesInvalidError) as caught:
        env.check(lambda *a: calls.append(a))
    assert caught.value.exit_code == 3
    assert calls == []


@pytest.mark.parametrize("which", ["manifest.json", "config.json"])
def test_invalid_json_run_file_raises_run_files_invalid(env, which):
    (env.run / which).write_text("{nope")
    with pytest.raises(rc.RunFilesInvalidError):
        env.check()


def test_manifest_without_outputs_raises_run_files_invalid(env):
    env.write_manifest(outputs={})
    with pytest.raises(rc.RunFilesInvalidError):
        env.check()


def test_output_missing_from_run_dir_raises_output_missing(env):
    (env.run / "trades.parquet").unlink()
    calls = []
    with pytest.raises(rc.OutputMissingError) as caught:
        env.check(lambda *a: calls.append(a))
    assert caught.value.exit_code == 4
    assert calls == []


def test_snapshot_not_found_raises_named_error(env):
    env.write_manifest(snapshot_id="S404")
    with pytest.raises(rc.SnapshotNotFoundError) as caught:
        env.check()
    assert caught.value.exit_code == 5


def test_snapshot_path_traversal_id_is_invalid(env):
    env.write_manifest(snapshot_id="../snapshots/S1")
    with pytest.raises(rc.RunFilesInvalidError):
        env.check()


def test_snapshot_failing_verification_raises_named_error(env):
    (env.snap / "a.txt").write_text("tampered")
    calls = []
    with pytest.raises(rc.SnapshotVerificationError) as caught:
        env.check(lambda *a: calls.append(a))
    assert caught.value.exit_code == 6
    assert calls == []


def test_snapshot_hash_differing_from_manifest_raises_named_error(env):
    env.write_manifest(snapshot_hash="0" * 64)
    with pytest.raises(rc.SnapshotHashMismatchError) as caught:
        env.check()
    assert caught.value.exit_code == 7


def test_precondition_exit_codes_are_distinct():
    errors = [
        rc.RunFilesInvalidError,
        rc.OutputMissingError,
        rc.SnapshotNotFoundError,
        rc.SnapshotVerificationError,
        rc.SnapshotHashMismatchError,
        rc.OutDirError,
    ]
    codes = [e.exit_code for e in errors]
    assert len(set(codes)) == len(codes)
    assert all(c not in (0, 1, 2, rc.EXIT_RERUN_ERROR) for c in codes)


def test_output_missing_in_rerun_is_a_difference(env):
    def rerun(config, snapshot_dir, out_dir):
        env.faithful_rerun(config, snapshot_dir, out_dir)
        (out_dir / "trades.parquet").unlink()

    report = env.check(rerun)
    assert report.status == "differs"
    diff = report.differences[0]
    assert (diff.file, diff.reason, diff.new) == (
        "trades.parquet",
        "missing_in_rerun",
        None,
    )


def test_extra_file_in_rerun_is_a_difference(env):
    def rerun(config, snapshot_dir, out_dir):
        env.faithful_rerun(config, snapshot_dir, out_dir)
        (out_dir / "extra.csv").write_bytes(b"x")

    report = env.check(rerun)
    assert report.status == "differs"
    diff = report.differences[0]
    assert (diff.file, diff.reason, diff.stored) == (
        "extra.csv",
        "extra_in_rerun",
        None,
    )
    assert diff.new == sha(b"x")


def test_dirty_manifest_warns_without_changing_reproduced_status(env):
    env.write_manifest(git_dirty=True)
    report = env.check()
    assert report.status == "reproduced"
    assert report.warnings == ("stored run was made on a dirty git tree",)


def test_changed_commit_warns(env):
    report = env.check(git=FakeGit(sha="sha2"))
    assert report.status == "reproduced"
    assert report.warnings == ("git commit differs: stored sha1 current sha2",)


def test_changed_uv_lock_warns(env):
    env.lock.write_bytes(b"other")
    report = env.check()
    assert report.status == "reproduced"
    assert report.warnings == (
        f"uv.lock differs: stored {sha(b'lock')} current {sha(b'other')}",
    )


def test_unavailable_git_and_lock_warn_not_fail(env):
    env.lock.unlink()
    report = env.check(git=BrokenGit())
    assert report.status == "reproduced"
    assert len(report.warnings) == 2


def test_differing_output_with_warning_is_still_differs(env):
    report = env.check(altered_rerun, git=FakeGit(sha="sha2"))
    assert report.status == "differs"
    assert len(report.warnings) == 1


def test_rerun_raising_gives_error_status_and_exit_code(env):
    def rerun(config, snapshot_dir, out_dir):
        raise RuntimeError("boom")

    report = env.check(rerun)
    assert report.status == "error"
    assert report.error == "RuntimeError: boom"
    assert report.exit_code == rc.EXIT_RERUN_ERROR
    assert "error: RuntimeError: boom" in report.render_text()


def test_report_json_is_sorted_and_byte_identical_for_same_inputs(env, tmp_path):
    first = env.check(altered_rerun)
    text = (env.root / "out" / "reproducibility_report.json").read_text()
    second = env.check(altered_rerun, out_dir=tmp_path / "out2")
    assert (tmp_path / "out2" / "reproducibility_report.json").read_text() == text
    assert text == render_manifest(first.to_dict())
    assert first.to_dict() == second.to_dict()
    assert list(json.loads(text)) == sorted(json.loads(text))


@pytest.mark.parametrize("where", ["run", "inside", "nonempty"])
def test_unusable_out_dir_raises_out_dir_error_without_rerun(env, where):
    out = {
        "run": env.run,
        "inside": env.run / "sub",
        "nonempty": env.snaps,
    }[where]
    calls = []
    with pytest.raises(rc.OutDirError):
        env.check(lambda *a: calls.append(a), out_dir=out)
    assert calls == []


def test_cli_reproduce_returns_report_exit_code(env, capsys):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers()
    make_backtest_reproduce_registrar(env.faithful_rerun, lambda: FakeGit())(commands)
    args = parser.parse_args(
        [
            "reproduce",
            str(env.run),
            "--out",
            str(env.root / "cli-out"),
            "--snapshots-root",
            str(env.snaps),
            "--lock-path",
            str(env.lock),
        ]
    )
    assert args.handler(args) == 0
    assert "status: reproduced" in capsys.readouterr().out


def test_cli_reproduce_precondition_error_exits_with_its_code(env, capsys):
    (env.run / "manifest.json").unlink()
    code = main(["backtest", "reproduce", str(env.run), "--out", str(env.root / "o")])
    assert code == 3
    assert "RunFilesInvalidError" in capsys.readouterr().err
