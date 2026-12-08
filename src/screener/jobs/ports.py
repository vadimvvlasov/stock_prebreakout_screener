"""Queue ports. Callers and the worker loop depend on these, not on psycopg."""

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, Protocol

from screener.jobs.models import CancelOutcome, Claim, ClaimedJob, JobRecord, JobStatus
from screener.services.handlers import Progress
from screener.services.models import ResultRef, RunType


class JobQueue(Protocol):
    """What the API side needs: enqueue, poll, cancel."""

    def enqueue(
        self, run_type: RunType, params: Mapping[str, Any], *, max_attempts: int = ...
    ) -> str: ...

    def get(self, job_id: str) -> JobRecord | None: ...

    def request_cancel(self, job_id: str) -> CancelOutcome:
        """Raises ``RunNotFoundError`` for an unknown id."""
        ...


class JobWorkerStore(Protocol):
    """What a worker needs. Every write is fenced by the ``Claim``; ``False`` or
    ``None`` from a write means the job was lost and nothing was written."""

    def claim_next(self, worker_id: str) -> ClaimedJob | None: ...

    def recover_stale(
        self, lease_timeout: timedelta, retry_delay: Callable[[int], timedelta]
    ) -> int: ...

    def heartbeat(self, claim: Claim) -> bool: ...

    def report_progress(self, claim: Claim, progress: Progress) -> bool: ...

    def report_stage(self, claim: Claim, stage: str) -> bool: ...

    def is_cancel_requested(self, claim: Claim) -> bool | None:
        """``None`` when the claim no longer owns the job."""
        ...

    def finish_succeeded(self, claim: Claim, result: ResultRef) -> JobStatus | None:
        """``succeeded``, or ``cancelled`` when a cancel was requested meanwhile."""
        ...

    def finish_failed(self, claim: Claim, error_code: str) -> bool: ...

    def finish_cancelled(self, claim: Claim) -> bool: ...

    def schedule_retry(self, claim: Claim, error_code: str, available_at: datetime) -> bool:
        """``retrying`` while attempts remain, else ``failed`` with the same code."""
        ...
