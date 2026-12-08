"""POST /screener-runs and /backtest-runs against real PostgreSQL."""

import re

import pytest

from screener.services.models import RunType
from tests.support.runs import (
    BACKTEST_BODY,
    COMMIT,
    SCREENER_BODY,
    SNAPSHOT_ID,
    PublishingHandler,
    harness,
)

SCREENER, BACKTEST = "/api/v1/screener-runs", "/api/v1/backtest-runs"
UTC_INSTANT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")


def _counts(db) -> tuple[int, int, int]:
    with db() as conn:
        return tuple(
            conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("runs", "jobs", "idempotency_keys")
        )


class RaisingHandler:
    synthetic = True

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, params, ctx):
        self.calls += 1
        raise AssertionError("a handler must not run inside the request")


@pytest.mark.parametrize(("path", "body"), [(SCREENER, SCREENER_BODY), (BACKTEST, BACKTEST_BODY)])
def test_create_returns_202_with_location_and_rows_exist(db, clock, path, body):
    raising = RaisingHandler()
    h = harness(db, clock, make_handlers=lambda _: {RunType.SCREENER: raising, RunType.BACKTEST: raising})
    response = h.client.post(path, json=body)
    assert response.status_code == 202
    data = response.json()
    assert set(data) == {"job_id", "run_id", "status", "status_url", "created_at"}
    assert data["status"] == "queued"
    assert response.headers["Location"] == data["status_url"] == f"/api/v1/jobs/{data['job_id']}"
    assert UTC_INSTANT.match(data["created_at"])
    assert _counts(db) == (1, 1, 0)
    assert raising.calls == 0


def test_created_run_is_readable_with_provenance_and_null_results(db, clock):
    h = harness(db, clock)
    run_id = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    run = h.client.get(f"{SCREENER}/{run_id}").json()
    assert (run["status"], run["as_of_date"], run["data_through"]) == ("queued", "2026-01-02", "2026-01-02")
    assert (run["counts_by_state"], run["evaluated"], run["facets"]) == (None, None, None)
    p = run["provenance"]
    assert (p["snapshot_id"], p["algorithm_commit"], p["adjustment_mode"]) == (
        SNAPSHOT_ID, COMMIT, "split_adjusted",
    )
    assert (p["data_kind"], p["synthetic"]) == ("synthetic", True)
    assert p["pit"] == {
        "labels": ["SURVIVORSHIP_BIASED", "GICS_HISTORICAL_UNAVAILABLE"],
        "limitations": ["Current universe only"],
        "status": "survivorship_biased",
    }


def test_provenance_does_not_change_when_the_snapshot_changes_later(db, clock):
    from dataclasses import replace

    from tests.support.runs import SNAPSHOT

    h = harness(db, clock)
    run_id = h.client.post(SCREENER, json=SCREENER_BODY).json()["run_id"]
    before = h.client.get(f"{SCREENER}/{run_id}").json()["provenance"]
    later = harness(db, clock, snapshots=[replace(SNAPSHOT, snapshot_hash="b" * 64, pit_labels=None)])
    assert later.client.get(f"{SCREENER}/{run_id}").json()["provenance"] == before


@pytest.mark.parametrize(
    ("over", "status", "code"),
    [
        ({"snapshot_id": "unknown"}, 422, "SNAPSHOT_NOT_FOUND"),
        ({"snapshot_id": "synthetic-bad"}, 422, "SNAPSHOT_INVALID"),
        ({"rule_set_version_id": "unknown"}, 422, "RULE_VERSION_NOT_FOUND"),
        ({"as_of_date": "2026-01-05"}, 422, "VALIDATION_ERROR"),
    ],
)
def test_screener_rejections_create_nothing(db, clock, over, status, code):
    h = harness(db, clock)
    response = h.client.post(
        SCREENER, json=SCREENER_BODY | over, headers={"Idempotency-Key": "k-reject"}
    )
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert _counts(db) == (0, 0, 0)


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"execution_model_version_id": "unknown"}, "EXECUTION_MODEL_NOT_FOUND"),
        ({"start_date": "2026-01-01", "end_date": "2025-01-01"}, "VALIDATION_ERROR"),
        ({"end_date": "2026-01-03"}, "VALIDATION_ERROR"),
    ],
)
def test_backtest_rejections_create_nothing(db, clock, over, code):
    h = harness(db, clock)
    response = h.client.post(BACKTEST, json=BACKTEST_BODY | over, headers={"Idempotency-Key": "k"})
    assert (response.status_code, response.json()["code"]) == (422, code)
    assert _counts(db) == (0, 0, 0)


@pytest.mark.parametrize(("path", "body"), [(SCREENER, SCREENER_BODY), (BACKTEST, BACKTEST_BODY)])
def test_no_handler_registered_is_503_and_creates_nothing(db, clock, path, body):
    h = harness(db, clock, with_handlers=False)
    response = h.client.post(path, json=body, headers={"Idempotency-Key": "k"})
    assert (response.status_code, response.json()["code"]) == (503, "RUN_HANDLER_NOT_AVAILABLE")
    assert _counts(db) == (0, 0, 0)


def test_only_the_registered_run_type_is_creatable(db, clock):
    h = harness(
        db, clock, make_handlers=lambda p: {RunType.SCREENER: PublishingHandler(lambda job: None)}
    )
    assert h.client.post(SCREENER, json=SCREENER_BODY).status_code == 202
    assert h.client.post(BACKTEST, json=BACKTEST_BODY).status_code == 503


def test_manifest_without_kind_or_pit_labels_gives_null_not_default(db, clock, tmp_path):
    from screener.services.snapshots import FilesystemSnapshotCatalog
    from tests.support.snapshots import make_snapshot

    make_snapshot(tmp_path, "plain")
    h = harness(db, clock, catalog=FilesystemSnapshotCatalog(tmp_path))
    run_id = h.client.post(SCREENER, json=SCREENER_BODY | {"snapshot_id": "plain"}).json()["run_id"]
    p = h.client.get(f"{SCREENER}/{run_id}").json()["provenance"]
    assert (p["data_kind"], p["synthetic"], p["adjustment_mode"], p["data_through"]) == (None,) * 4
    assert (p["provider_id"], p["universe_snapshot_id"], p["data_quality_summary"]) == (None,) * 3
    assert p["pit"] == {"labels": None, "limitations": None, "status": "unverified"}
    assert len(p["snapshot_hash"]) == 64
