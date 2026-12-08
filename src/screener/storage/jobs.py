"""``JobStore`` over the ADR-033 queue: only public job fields leave this module."""

from screener.jobs.models import JobRecord
from screener.jobs.postgres_queue import PostgresJobQueue
from screener.services.errors import RunNotFoundError
from screener.services.ports import CancelResult, JobView
from screener.storage.common import unavailable_on_connection_loss


def job_view(record: JobRecord) -> JobView:
    """Drops ``worker_id``, ``params``, ``available_at`` and ``result_synthetic``."""
    return JobView(
        id=record.id,
        type=record.type,
        status=record.status,
        params_hash=record.params_hash,
        created_at=record.created_at,
        started_at=record.started_at,
        updated_at=record.updated_at,
        finished_at=record.finished_at,
        current_stage=record.current_stage,
        progress_completed=record.progress_completed,
        progress_total=record.progress_total,
        progress_unit=record.progress_unit,
        heartbeat_at=record.heartbeat_at,
        attempt=record.attempt,
        max_attempts=record.max_attempts,
        result_run_id=record.result_run_id,
        error_code=record.error_code,
        cancellation_requested_at=record.cancellation_requested_at,
    )


class PostgresJobStore:
    def __init__(self, queue: PostgresJobQueue) -> None:
        self._queue = queue

    def get(self, job_id: str) -> JobView | None:
        with unavailable_on_connection_loss():
            record = self._queue.get(job_id)
        return None if record is None else job_view(record)

    def request_cancel(self, job_id: str) -> CancelResult | None:
        try:
            with unavailable_on_connection_loss():
                outcome = self._queue.request_cancel(job_id)
        except RunNotFoundError:
            return None
        return CancelResult(job_view(outcome.job), outcome.already_terminal)
