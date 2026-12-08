"""PostgreSQL implementation of the job queue ports (plain parameterized SQL).

Each method is one short transaction on its own connection from the source; no
transaction is held while a handler runs. Times come from the injected clock.
"""

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock, SystemClock
from screener.jobs.models import (
    LEASE_EXPIRED,
    TERMINAL_STATUSES,
    CancelOutcome,
    Claim,
    ClaimedJob,
    JobRecord,
    JobStatus,
)
from screener.jobs.params import params_hash
from screener.jobs.policy import DEFAULT_MAX_ATTEMPTS
from screener.services.errors import RunNotFoundError
from screener.services.handlers import Progress
from screener.services.models import ResultRef, RunType

_OWNED = """
    id = %(id)s AND worker_id = %(worker)s AND attempt = %(attempt)s
    AND status IN ('running', 'cancel_requested')
"""


class PostgresJobQueue:
    def __init__(self, source: ConnectionSource, clock: Clock | None = None) -> None:
        self._source = source
        self._clock = clock or SystemClock()

    # -- API side -----------------------------------------------------------

    def enqueue(
        self,
        run_type: RunType,
        params: Mapping[str, Any],
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> str:
        with self._source() as conn:
            return self.enqueue_in(conn, run_type, params, max_attempts=max_attempts)

    def enqueue_in(
        self,
        conn: Connection,
        run_type: RunType,
        params: Mapping[str, Any],
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        now: datetime | None = None,
    ) -> str:
        """Insert a queued job on the caller's connection, inside the caller's
        transaction (run creation commits run, job and idempotency key together)."""
        job_id, now = str(uuid.uuid4()), now or self._clock.now()
        conn.execute(
            """INSERT INTO jobs (id, type, status, params, params_hash, created_at,
                                 updated_at, available_at, attempt, max_attempts)
               VALUES (%s, %s, 'queued', %s, %s, %s, %s, %s, 0, %s)""",
            (job_id, run_type.value, Jsonb(dict(params)), params_hash(params),
             now, now, now, max_attempts),
        )
        return job_id

    def get(self, job_id: str) -> JobRecord | None:
        key = _uuid_or_none(job_id)
        if key is None:
            return None
        with self._source() as conn:
            return _record(_fetch_one(conn, "SELECT * FROM jobs WHERE id = %s", (key,)))

    def request_cancel(self, job_id: str) -> CancelOutcome:
        key, now = _uuid_or_none(job_id), self._clock.now()
        with self._source() as conn:
            row = _fetch_one(conn, "SELECT * FROM jobs WHERE id = %s FOR UPDATE", (key,)) if key else None
            if row is None:
                raise RunNotFoundError
            status = JobStatus(row["status"])
            if status in TERMINAL_STATUSES:
                return CancelOutcome(_record(row), already_terminal=True)
            if status is JobStatus.CANCEL_REQUESTED:
                return CancelOutcome(_record(row), already_terminal=False)
            immediate = status in (JobStatus.QUEUED, JobStatus.RETRYING)
            updated = _fetch_one(
                conn,
                """UPDATE jobs SET status = %(status)s, cancellation_requested_at = %(now)s,
                       finished_at = %(finished)s, updated_at = %(now)s
                   WHERE id = %(id)s RETURNING *""",
                {
                    "status": (JobStatus.CANCELLED if immediate else JobStatus.CANCEL_REQUESTED).value,
                    "now": now,
                    "finished": now if immediate else None,
                    "id": key,
                },
            )
            return CancelOutcome(_record(updated), already_terminal=False)

    # -- worker side --------------------------------------------------------

    def claim_next(self, worker_id: str) -> ClaimedJob | None:
        now = self._clock.now()
        with self._source() as conn:
            row = _fetch_one(
                conn,
                """WITH next AS (
                       SELECT id FROM jobs
                       WHERE status = 'queued'
                          OR (status = 'retrying' AND available_at <= %(now)s)
                       ORDER BY created_at, id
                       LIMIT 1 FOR UPDATE SKIP LOCKED)
                   UPDATE jobs SET status = 'running', worker_id = %(worker)s,
                       attempt = attempt + 1, started_at = COALESCE(started_at, %(now)s),
                       heartbeat_at = %(now)s, updated_at = %(now)s,
                       current_stage = NULL, progress_completed = NULL,
                       progress_total = NULL, progress_unit = NULL
                   FROM next WHERE jobs.id = next.id RETURNING jobs.*""",
                {"now": now, "worker": worker_id},
            )
        if row is None:
            return None
        claim = Claim(str(row["id"]), worker_id, row["attempt"])
        return ClaimedJob(claim, RunType(row["type"]), row["params"])

    def recover_stale(
        self, lease_timeout: timedelta, retry_delay: Callable[[int], timedelta]
    ) -> int:
        now = self._clock.now()
        with self._source() as conn:
            stale = conn.cursor(row_factory=dict_row).execute(
                """SELECT id, status, attempt, max_attempts FROM jobs
                   WHERE status IN ('running', 'cancel_requested')
                     AND heartbeat_at < %s
                   FOR UPDATE SKIP LOCKED""",
                (now - lease_timeout,),
            ).fetchall()
            for row in stale:
                _recover_one(conn, row, now, retry_delay)
        return len(stale)

    def heartbeat(self, claim: Claim) -> bool:
        return self._fenced(
            claim, "heartbeat_at = %(now)s, updated_at = %(now)s", {}
        )

    def report_progress(self, claim: Claim, progress: Progress) -> bool:
        return self._fenced(
            claim,
            """progress_completed = %(completed)s, progress_total = %(total)s,
               progress_unit = %(unit)s, updated_at = %(now)s""",
            {"completed": progress.completed, "total": progress.total, "unit": progress.unit},
        )

    def report_stage(self, claim: Claim, stage: str) -> bool:
        return self._fenced(
            claim, "current_stage = %(stage)s, updated_at = %(now)s", {"stage": stage}
        )

    def is_cancel_requested(self, claim: Claim) -> bool | None:
        with self._source() as conn:
            row = _fetch_one(
                conn,
                """SELECT status, worker_id, attempt FROM jobs WHERE id = %s""",
                (claim.job_id,),
            )
        owned = (
            row is not None
            and row["worker_id"] == claim.worker_id
            and row["attempt"] == claim.attempt
            and row["status"] in (JobStatus.RUNNING, JobStatus.CANCEL_REQUESTED)
        )
        return row["status"] == JobStatus.CANCEL_REQUESTED if owned else None

    def finish_succeeded(self, claim: Claim, result: ResultRef) -> JobStatus | None:
        now = self._clock.now()
        with self._source() as conn:
            row = _fetch_one(
                conn,
                f"""UPDATE jobs SET
                       status = CASE WHEN status = 'cancel_requested'
                                     THEN 'cancelled' ELSE 'succeeded' END,
                       result_run_id = CASE WHEN status = 'cancel_requested'
                                            THEN NULL ELSE %(run)s END,
                       result_synthetic = CASE WHEN status = 'cancel_requested'
                                               THEN NULL ELSE %(synthetic)s END,
                       finished_at = %(now)s, updated_at = %(now)s
                   WHERE {_OWNED} RETURNING status""",
                {**_who(claim), "run": result.run_id, "synthetic": result.synthetic, "now": now},
            )
        return JobStatus(row["status"]) if row else None

    def finish_failed(self, claim: Claim, error_code: str) -> bool:
        return self._fenced(
            claim,
            """status = 'failed', error_code = %(code)s,
               finished_at = %(now)s, updated_at = %(now)s""",
            {"code": error_code},
        )

    def finish_cancelled(self, claim: Claim) -> bool:
        return self._fenced(
            claim,
            "status = 'cancelled', finished_at = %(now)s, updated_at = %(now)s",
            {},
        )

    def schedule_retry(self, claim: Claim, error_code: str, available_at: datetime) -> bool:
        return self._fenced(
            claim,
            """status = CASE WHEN status = 'cancel_requested' THEN 'cancelled'
                             WHEN attempt < max_attempts THEN 'retrying'
                             ELSE 'failed' END,
               available_at = %(available)s, error_code = %(code)s,
               finished_at = CASE WHEN status = 'cancel_requested' OR attempt >= max_attempts
                                  THEN %(now)s END,
               updated_at = %(now)s""",
            {"code": error_code, "available": available_at},
        )

    def _fenced(self, claim: Claim, assignments: str, extra: dict[str, Any]) -> bool:
        """Run ``UPDATE ... SET <assignments>`` only if the claim still owns the job."""
        params = {**_who(claim), **extra, "now": self._clock.now()}
        with self._source() as conn:
            # `assignments` is one of the fixed fragments above, never caller input.
            cursor = conn.execute(f"UPDATE jobs SET {assignments} WHERE {_OWNED}", params)
            return cursor.rowcount == 1


def _recover_one(conn: Connection, row: dict, now: datetime, retry_delay) -> None:
    status, attempt = JobStatus(row["status"]), row["attempt"]
    if status is JobStatus.CANCEL_REQUESTED:
        new_status, available = JobStatus.CANCELLED, None
    elif attempt < row["max_attempts"]:
        new_status, available = JobStatus.RETRYING, now + retry_delay(attempt)
    else:
        new_status, available = JobStatus.FAILED, None
    conn.execute(
        """UPDATE jobs SET status = %(status)s, error_code = %(code)s,
               available_at = COALESCE(%(available)s, available_at),
               finished_at = %(finished)s, updated_at = %(now)s
           WHERE id = %(id)s""",
        {
            "status": new_status.value,
            "code": None if new_status is JobStatus.CANCELLED else LEASE_EXPIRED,
            "available": available,
            "finished": None if new_status is JobStatus.RETRYING else now,
            "now": now,
            "id": row["id"],
        },
    )


def _who(claim: Claim) -> dict[str, Any]:
    return {"id": claim.job_id, "worker": claim.worker_id, "attempt": claim.attempt}


def _uuid_or_none(job_id: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(job_id)
    except (ValueError, AttributeError, TypeError):
        return None


def _fetch_one(conn: Connection, sql: str, params) -> dict | None:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchone()


def _record(row: dict | None) -> JobRecord | None:
    if row is None:
        return None
    values = {
        key: value.astimezone(UTC) if isinstance(value, datetime) else value
        for key, value in row.items()
    }
    values["id"] = str(values["id"])
    values["type"] = RunType(values["type"])
    values["status"] = JobStatus(values["status"])
    return JobRecord(**values)
