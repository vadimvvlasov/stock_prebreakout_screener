"""Job polling and cancellation (ADR-033 statuses, ADR-035 HTTP mapping)."""

from screener.services.errors import JobNotCancellableError, JobNotFoundError
from screener.services.ports import JobStore, JobView


class JobService:
    def __init__(self, store: JobStore) -> None:
        self._store = store

    def get(self, job_id: str) -> JobView:
        job = self._store.get(job_id)
        if job is None:
            raise JobNotFoundError
        return job

    def cancel(self, job_id: str) -> JobView:
        """``queued``/``retrying`` end ``cancelled``; ``running`` and
        ``cancel_requested`` become (stay) ``cancel_requested``; a terminal job
        is unchanged and raises ``JobNotCancellableError``."""
        result = self._store.request_cancel(job_id)
        if result is None:
            raise JobNotFoundError
        if result.already_terminal:
            raise JobNotCancellableError
        return result.job
