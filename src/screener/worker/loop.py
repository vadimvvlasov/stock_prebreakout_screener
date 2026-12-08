"""The worker loop: beat, recover stale jobs, claim, run, sleep when idle."""

import logging
import threading
import time

from screener.jobs.policy import JobPolicy
from screener.jobs.ports import JobWorkerStore
from screener.worker.liveness import LivenessRecorder
from screener.worker.runner import JobRunner
from screener.worker.settings import WorkerSettings

log = logging.getLogger("screener.worker")


class Worker:
    def __init__(
        self,
        store: JobWorkerStore,
        runner: JobRunner,
        policy: JobPolicy,
        settings: WorkerSettings,
        worker_id: str,
        liveness: LivenessRecorder | None = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._policy = policy
        self._settings = settings
        self._worker_id = worker_id
        self._liveness = liveness
        self._threads: list[threading.Thread] = []

    def tick(self) -> int:
        """Record a liveness beat, recover stale jobs, then claim up to the free
        slots. Returns the number of jobs started; their handlers run on daemon
        threads. Ticks run every poll interval even with all slots busy."""
        self._beat()
        self._threads = [t for t in self._threads if t.is_alive()]
        recovered = self._store.recover_stale(self._policy.lease_timeout, self._policy.retry_delay)
        if recovered:
            log.info("recovered %d stale job(s)", recovered)
        started = 0
        while len(self._threads) < self._settings.concurrency:
            job = self._store.claim_next(self._worker_id)
            if job is None:
                break
            thread = threading.Thread(target=self._runner.run, args=(job,), daemon=True)
            self._threads.append(thread)
            thread.start()
            started += 1
        return started

    def _beat(self) -> None:
        if self._liveness is None:
            return
        try:
            self._liveness.beat(self._worker_id)
        except Exception:  # a missed beat is not fatal; readiness turns degraded
            log.warning("worker liveness beat failed", exc_info=True)

    def _forget(self) -> None:
        if self._liveness is None:
            return
        try:
            self._liveness.forget(self._worker_id)
        except Exception:  # the row goes stale on its own
            log.warning("worker liveness cleanup failed", exc_info=True)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait for running jobs; ``True`` when none is left."""
        deadline = None if timeout is None else time.monotonic() + timeout
        for thread in list(self._threads):
            thread.join(None if deadline is None else max(0.0, deadline - time.monotonic()))
        self._threads = [t for t in self._threads if t.is_alive()]
        return not self._threads

    def run(self, stop: threading.Event) -> None:
        """Loop until ``stop`` is set, then give running jobs a bounded grace
        period; a job still running after it is left to stale recovery. The
        liveness row is removed on the way out, so readiness turns degraded."""
        try:
            while not stop.is_set():
                if self.tick() == 0:
                    stop.wait(self._settings.poll_interval.total_seconds())
            if not self.wait_idle(self._settings.shutdown_grace.total_seconds()):
                log.warning("shutdown grace over; leaving unfinished job(s) to lease recovery")
        finally:
            self._forget()
