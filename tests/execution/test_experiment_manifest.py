import hashlib
import json
import subprocess
from datetime import UTC, datetime

import pytest

from screener.domain.enums import PitLabel
from screener.domain.pit import PitLabelSet
from screener.execution.execution_model import DEFAULT_EXECUTION_MODEL
from screener.execution.experiment_manifest import (
    ExperimentManifestError,
    LocalFileStore,
    SubprocessGit,
    write_experiment_files,
)


class FakeGit:
    def __init__(self, sha="abc123", dirty=False):
        self.sha, self.dirty = sha, dirty

    def head_sha(self):
        return self.sha

    def is_dirty(self):
        return self.dirty


@pytest.fixture
def env(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "trades.parquet").write_bytes(b"trades-bytes")
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "manifest.json").write_text(
        json.dumps(
            {"snapshot_id": "S1", "snapshot_hash": "H1", "universe_snapshot_id": "U1"}
        )
    )
    lock = tmp_path / "uv.lock"
    lock.write_bytes(b"lock")
    return run, snap, lock


def write(env, **over):
    run, snap, lock = env
    kwargs: dict = {
        "parameter_set_id": "p1",
        "parameters": {"a": 1},
        "rule_version": "r1",
        "model": DEFAULT_EXECUTION_MODEL,
        "horizon_weeks": 12,
        "snapshot_dir": snap,
        "classification_mapping_version": "m1",
        "pit_labels": PitLabelSet([PitLabel.SURVIVORSHIP_BIASED]),
        "git": FakeGit(),
        "store": LocalFileStore(),
        "lock_path": lock,
    }
    kwargs.update(over)
    return write_experiment_files(run, **kwargs)


def load(run):
    return json.loads((run / "manifest.json").read_text())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def test_write_manifest_has_required_fields(env):
    write(env)
    m = load(env[0])
    assert m["snapshot_id"] == "S1" and m["snapshot_hash"] == "H1"
    assert m["universe_snapshot_id"] == "U1"
    assert m["git_commit_sha"] == "abc123" and m["git_dirty"] is False
    assert m["uv_lock_sha256"] == sha(b"lock")
    assert m["classification_mapping_version"] == "m1"
    assert m["pit_labels"] == ["SURVIVORSHIP_BIASED"]
    assert m["execution_model"]["version"] == "exec-v1"
    assert m["outputs"]["trades.parquet"] == sha(b"trades-bytes")
    assert m["outputs"]["config.json"] == sha((env[0] / "config.json").read_bytes())


def test_config_has_run_parameters(env):
    write(env)
    c = json.loads((env[0] / "config.json").read_text())
    assert c["parameter_set_id"] == "p1" and c["parameters"] == {"a": 1}
    assert c["horizon_weeks"] == 12 and c["rule_version"] == "r1"
    assert c["execution_model"]["slippage_bps"] == 10.0
    assert (env[0] / "config.json").read_text().endswith("}\n")


def test_identical_inputs_give_identical_bytes(env):
    write(env)
    first = [(env[0] / n).read_bytes() for n in ("config.json", "manifest.json")]
    write(env)
    second = [(env[0] / n).read_bytes() for n in ("config.json", "manifest.json")]
    assert first == second


def test_no_absolute_path_in_files(env, tmp_path):
    write(env)
    for n in ("config.json", "manifest.json"):
        assert str(tmp_path) not in (env[0] / n).read_text()


def test_changed_parameter_changes_manifest(env):
    write(env)
    before = load(env[0])
    write(env, parameters={"a": 2})
    after = load(env[0])
    assert before["outputs"]["config.json"] != after["outputs"]["config.json"]


def test_changed_trades_byte_changes_output_hash(env):
    write(env)
    before = load(env[0])
    (env[0] / "trades.parquet").write_bytes(b"trades-bytez")
    write(env)
    assert (
        load(env[0])["outputs"]["trades.parquet"] != before["outputs"]["trades.parquet"]
    )


def test_dirty_tree_is_recorded(env):
    write(env, git=FakeGit(dirty=True))
    assert load(env[0])["git_dirty"] is True


def test_clock_field_listed_as_non_deterministic(env):
    write(env, clock=lambda: datetime(2024, 1, 2, tzinfo=UTC))
    m = load(env[0])
    assert m["non_deterministic"]["created_at"].startswith("2024-01-02")
    assert m["non_deterministic_fields"] == ["non_deterministic"]


def test_naive_clock_fails(env):
    with pytest.raises(ExperimentManifestError):
        write(env, clock=lambda: datetime(2024, 1, 2))


def _no_lock(env):
    return {"lock_path": env[2].with_name("nolock")}


def _no_snap(env):
    return {"snapshot_dir": env[1].with_name("nosnap")}


def _no_out(env):
    return {"output_names": ("trades.parquet", "extra.bin")}


@pytest.mark.parametrize(
    "over",
    [
        _no_lock,
        _no_snap,
        _no_out,
        lambda e: {"rule_version": " "},
        lambda e: {"parameter_set_id": ""},
        lambda e: {"classification_mapping_version": None},
        lambda e: {"classification_mapping_version": ""},
        lambda e: {"pit_labels": None},
        lambda e: {"output_names": ("other.bin",)},
    ],
)
def test_bad_input_fails_and_writes_nothing(env, over):
    with pytest.raises(ExperimentManifestError):
        write(env, **over(env))
    assert not (env[0] / "config.json").exists()
    assert not (env[0] / "manifest.json").exists()


def test_empty_snapshot_id_fails(env):
    (env[1] / "manifest.json").write_text(
        json.dumps(
            {"snapshot_id": "", "snapshot_hash": "H", "universe_snapshot_id": "U"}
        )
    )
    with pytest.raises(ExperimentManifestError):
        write(env)


def test_rename_failure_leaves_no_files(env, monkeypatch):
    import os

    real = os.replace
    calls = []

    def flaky(a, b):
        if calls:
            raise OSError("boom")
        calls.append(1)
        real(a, b)

    monkeypatch.setattr(os, "replace", flaky)
    with pytest.raises(OSError):
        write(env)
    assert [p.name for p in env[0].iterdir()] == ["trades.parquet"]


def test_subprocess_git_outside_repo_fails(tmp_path):
    with pytest.raises(ExperimentManifestError):
        SubprocessGit(tmp_path).head_sha()


def test_subprocess_git_reads_sha_and_dirty(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    (tmp_path / "f").write_text("x")
    git("add", "f")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "m")
    g = SubprocessGit(tmp_path)
    assert len(g.head_sha()) == 40 and g.is_dirty() is False
    (tmp_path / "f").write_text("y")
    assert g.is_dirty() is True


def test_write_without_trades_allowed_when_not_required(env):
    run, _, _ = env
    (run / "extra.json").write_bytes(b"{}")
    write(env, output_names=("extra.json",), require_trades=False)
    assert set(load(run)["outputs"]) == {"extra.json", "config.json"}


def test_write_without_trades_still_refused_by_default(env):
    with pytest.raises(ExperimentManifestError, match="trades.parquet"):
        write(env, output_names=("config.json",))
