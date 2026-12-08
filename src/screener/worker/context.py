"""The ``RunContext`` a handler receives: every call is a short fenced write."""

import threading

from screener.jobs.models import Claim, JobLostError
from screener.jobs.ports import JobWorkerStore
from screener.services.handlers import Progress


class JobRunContext:
    """Checkpoints raise ``JobLostError`` once the job is lost (a fenced write
    matched no row, here or in the automatic heartbeat) so the handler stops."""

    def __init__(self, claim: Claim, store: JobWorkerStore, lost: threading.Event) -> None:
        self._claim = claim
        self._store = store
        self._lost = lost

    @property
    def job_id(self) -> str:
        return self._claim.job_id

    @property
    def attempt(self) -> int:
        return self._claim.attempt

    def report_progress(self, completed: int, total: int | None, unit: str) -> None:
        progress = Progress(completed, total, unit)
        self._guard(self._store.report_progress(self._claim, progress))

    def report_stage(self, stage: str) -> None:
        self._guard(self._store.report_stage(self._claim, stage))

    def heartbeat(self) -> None:
        self._guard(self._store.heartbeat(self._claim))

    def is_cancel_requested(self) -> bool:
        self._guard(True)
        requested = self._store.is_cancel_requested(self._claim)
        self._guard(requested is not None)
        return bool(requested)

    def _guard(self, still_owned: bool) -> None:
        if not still_owned:
            self._lost.set()
        if self._lost.is_set():
            raise JobLostError
