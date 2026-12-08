"""Run creation: job, run and Idempotency-Key record in one transaction (ADR-035).

Same-key requests are serialized by a transaction-scoped advisory lock on
``(owner, key)``: the second one waits, then finds the committed record and
replays it (or conflicts). A record whose ``expires_at`` has passed is treated
as unknown and is overwritten.
"""

import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock
from screener.jobs.policy import DEFAULT_MAX_ATTEMPTS
from screener.jobs.postgres_queue import PostgresJobQueue
from screener.services.models import (
    IdempotencyKey,
    JobStatus,
    RunReceipt,
    RunSubmission,
    RunType,
)
from screener.services.normalize import canonical_json, normalized_request
from screener.services.ports import IdempotencyRecord
from screener.services.runs import replay
from screener.storage.codec import to_json
from screener.storage.common import fetch_one, unavailable_on_connection_loss, utc

DEFAULT_IDEMPOTENCY_TTL = timedelta(hours=24)

# (conn, run type, params, now) -> job id. Injectable so a test can fail after it.
JobInserter = Callable[[Connection, RunType, Mapping[str, Any], datetime], str]

_FIND = """
    SELECT k.run_type, k.request_hash, k.run_id, k.job_id, r.created_at, j.status
    FROM idempotency_keys k
    JOIN runs r ON r.id = k.run_id
    JOIN jobs j ON j.id = k.job_id
    WHERE k.owner = %(owner)s AND k.key = %(key)s AND k.expires_at > %(now)s
"""


class PostgresRunSubmitter:
    def __init__(
        self,
        source: ConnectionSource,
        queue: PostgresJobQueue,
        clock: Clock,
        *,
        idempotency_ttl: timedelta = DEFAULT_IDEMPOTENCY_TTL,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        insert_job: JobInserter | None = None,
    ) -> None:
        if idempotency_ttl <= timedelta(0):
            raise ValueError("idempotency_ttl must be positive")
        self._source = source
        self._clock = clock
        self._ttl = idempotency_ttl
        self._insert_job = insert_job or (
            lambda conn, run_type, params, now: queue.enqueue_in(
                conn, run_type, params, max_attempts=max_attempts, now=now
            )
        )

    def find_idempotent(self, key: IdempotencyKey) -> IdempotencyRecord | None:
        with unavailable_on_connection_loss(), self._source() as conn:
            return _record(fetch_one(conn, _FIND, _key_params(key, self._clock.now())))

    def submit(self, submission: RunSubmission) -> RunReceipt:
        request, key = submission.request, submission.idempotency
        with unavailable_on_connection_loss(), self._source() as conn:
            now = self._clock.now()
            if key is not None:
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 68))",
                    (canonical_json({"owner": key.owner, "key": key.key}),),
                )
                existing = _record(fetch_one(conn, _FIND, _key_params(key, now)))
                if existing is not None:
                    return replay(existing, request.run_type, submission.request_hash)
            params = normalized_request(request)
            job_id = self._insert_job(conn, request.run_type, params, now)
            run_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO runs (id, type, job_id, created_at, request, provenance)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (run_id, request.run_type.value, job_id, now, Jsonb(params),
                 Jsonb(to_json(submission.provenance))),
            )
            if key is not None:
                self._store_key(conn, key, submission, run_id, job_id, now)
        return RunReceipt(run_id, request.run_type, job_id, JobStatus.QUEUED, now)

    def _store_key(
        self,
        conn: Connection,
        key: IdempotencyKey,
        submission: RunSubmission,
        run_id: str,
        job_id: str,
        now: datetime,
    ) -> None:
        # Under the lock no live record exists; an expired one is replaced.
        conn.execute(
            """INSERT INTO idempotency_keys (owner, key, run_type, request_hash, run_id,
                                             job_id, created_at, expires_at)
               VALUES (%(owner)s, %(key)s, %(type)s, %(hash)s, %(run)s, %(job)s,
                       %(now)s, %(expires)s)
               ON CONFLICT (owner, key) DO UPDATE SET
                   run_type = EXCLUDED.run_type, request_hash = EXCLUDED.request_hash,
                   run_id = EXCLUDED.run_id, job_id = EXCLUDED.job_id,
                   created_at = EXCLUDED.created_at, expires_at = EXCLUDED.expires_at""",
            {
                **_key_params(key, now),
                "type": submission.request.run_type.value,
                "hash": submission.request_hash,
                "run": run_id,
                "job": job_id,
                "expires": now + self._ttl,
            },
        )


def _key_params(key: IdempotencyKey, now: datetime) -> dict[str, Any]:
    return {"owner": key.owner, "key": key.key, "now": now}


def _record(row: dict | None) -> IdempotencyRecord | None:
    if row is None:
        return None
    run_type = RunType(row["run_type"])
    receipt = RunReceipt(
        str(row["run_id"]),
        run_type,
        str(row["job_id"]),
        JobStatus(row["status"]),
        utc(row["created_at"]),
    )
    return IdempotencyRecord(run_type, row["request_hash"], receipt)
