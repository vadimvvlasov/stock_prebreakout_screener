"""Job records and value objects. Plain data, no database types."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

# JobStatus and TERMINAL_STATUSES live in the services layer (the API reads them);
# re-exported here for the queue and worker.
from screener.services.models import TERMINAL_STATUSES, JobStatus, RunType

__all__ = [
    "INTERNAL_ERROR",
    "LEASE_EXPIRED",
    "TERMINAL_STATUSES",
    "CancelOutcome",
    "Claim",
    "ClaimedJob",
    "JobLostError",
    "JobRecord",
    "JobStatus",
]

INTERNAL_ERROR = "INTERNAL_ERROR"
LEASE_EXPIRED = "LEASE_EXPIRED"


@dataclass(frozen=True)
class JobRecord:
    """The full job row. ``error_code`` is a stable code, never a message."""

    id: str
    type: RunType
    status: JobStatus
    params: dict[str, Any]
    params_hash: str
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    finished_at: datetime | None
    available_at: datetime
    current_stage: str | None
    progress_completed: int | None
    progress_total: int | None
    progress_unit: str | None
    heartbeat_at: datetime | None
    worker_id: str | None
    attempt: int
    max_attempts: int
    result_run_id: str | None
    result_synthetic: bool | None
    error_code: str | None
    cancellation_requested_at: datetime | None


@dataclass(frozen=True)
class Claim:
    """Fencing token: every worker write must match all three fields."""

    job_id: str
    worker_id: str
    attempt: int


@dataclass(frozen=True)
class ClaimedJob:
    claim: Claim
    type: RunType
    params: dict[str, Any]


@dataclass(frozen=True)
class CancelOutcome:
    job: JobRecord
    already_terminal: bool


class JobLostError(Exception):
    """A fenced write matched no row: this worker no longer owns the job."""
