import uuid
from datetime import UTC, datetime

import psycopg
import pytest

from screener.services.models import RunType

NOW = datetime(2026, 1, 5, tzinfo=UTC)
COLUMNS = {
    "id", "type", "status", "params", "params_hash", "created_at", "started_at",
    "updated_at", "finished_at", "available_at", "current_stage", "progress_completed",
    "progress_total", "progress_unit", "heartbeat_at", "worker_id", "attempt",
    "max_attempts", "result_run_id", "result_synthetic", "error_code",
    "cancellation_requested_at",
}
BASE = {
    "type": "screener", "status": "queued", "attempt": 0, "max_attempts": 3,
    "progress_completed": None, "progress_total": None,
    "result_run_id": None, "result_synthetic": None,
}


def _insert(db, **overrides):
    row = {**BASE, **overrides}
    with db() as conn:
        conn.execute(
            """INSERT INTO jobs (id, type, status, params, params_hash, created_at, updated_at,
                   available_at, attempt, max_attempts, progress_completed, progress_total,
                   result_run_id, result_synthetic)
               VALUES (%s, %s, %s, '{}', 'h', %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (str(uuid.uuid4()), row["type"], row["status"], NOW, NOW, NOW, row["attempt"],
             row["max_attempts"], row["progress_completed"], row["progress_total"],
             row["result_run_id"], row["result_synthetic"]),
        )


def test_jobs_table_has_exactly_the_specified_columns(db):
    with db() as conn:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'jobs'"
        ).fetchall()
    assert {r[0] for r in rows} == COLUMNS


def test_timestamp_columns_are_timestamptz(db):
    with db() as conn:
        rows = conn.execute(
            """SELECT data_type FROM information_schema.columns
               WHERE table_name = 'jobs' AND column_name LIKE '%\\_at'"""
        ).fetchall()
    assert {r[0] for r in rows} == {"timestamp with time zone"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "done"},
        {"type": "other"},
        {"progress_completed": 5, "progress_total": 4},
        {"attempt": 4, "max_attempts": 3},
        {"status": "succeeded"},
        {"status": "failed", "result_run_id": "r", "result_synthetic": False},
        {"status": "queued", "result_run_id": "r", "result_synthetic": False},
    ],
)
def test_check_constraints_reject_invalid_rows(db, overrides):
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert(db, **overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"progress_completed": 4, "progress_total": 4},
        {"attempt": 3, "max_attempts": 3},
        {"status": "succeeded", "result_run_id": "r", "result_synthetic": False},
        {"progress_completed": 4, "progress_total": None},
    ],
)
def test_check_constraints_accept_boundary_rows(db, overrides):
    _insert(db, **overrides)


@pytest.mark.parametrize(
    "status",
    ["queued", "running", "retrying", "cancel_requested", "succeeded", "failed", "cancelled"],
)
def test_each_of_the_seven_statuses_is_accepted(db, status):
    extra = {"result_run_id": "r", "result_synthetic": False} if status == "succeeded" else {}
    _insert(db, status=status, **extra)


def test_job_status_enum_has_exactly_seven_values_and_no_done():
    from screener.jobs.models import JobStatus

    assert {s.value for s in JobStatus} == {
        "queued", "running", "retrying", "cancel_requested", "succeeded", "failed", "cancelled",
    }


def test_run_types_match_the_type_check():
    assert {t.value for t in RunType} == {"screener", "backtest"}
