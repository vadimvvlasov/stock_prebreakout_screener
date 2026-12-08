"""Run one claimed job and record how it ended. Knows no SQL."""

import logging
import threading

import psycopg

from screener.jobs.clock import Clock
from screener.jobs.models import INTERNAL_ERROR, ClaimedJob, JobLostError
from screener.jobs.params import decode_request
from screener.jobs.policy import JobPolicy
from screener.jobs.ports import JobWorkerStore
from screener.services.errors import ServiceError, TransientJobError
from screener.services.handlers import HandlerRegistry, RunCancelled
from screener.worker.context import JobRunContext
from screener.worker.heartbeat import Heartbeater

log = logging.getLogger("screener.worker")


class JobRunner:
    """Outcome rules (ADR-033): transient errors retry, everything else is final.
    Only a stable error code is stored; the full error goes to the log."""

    def __init__(
        self,
        store: JobWorkerStore,
        registry: HandlerRegistry,
        policy: JobPolicy,
        clock: Clock,
    ) -> None:
        self._store = store
        self._registry = registry
        self._policy = policy
        self._clock = clock

    def run(self, job: ClaimedJob) -> None:
        claim = job.claim
        lost = threading.Event()
        ctx = JobRunContext(claim, self._store, lost)
        try:
            with Heartbeater(claim, self._store, self._policy.heartbeat_interval, lost):
                handler = self._registry.get(job.type)
                result = handler.execute(decode_request(job.type, job.params), ctx)
            if lost.is_set():
                raise JobLostError
            self._record(lambda: self._store.finish_succeeded(claim, result), claim.job_id)
        except JobLostError:
            log.warning("job %s lost by this worker; writing nothing", claim.job_id)
        except RunCancelled:
            self._record(lambda: self._store.finish_cancelled(claim), claim.job_id)
        except (TransientJobError, psycopg.OperationalError) as error:
            log.warning("job %s transient failure: %r", claim.job_id, error)
            code = error.code if isinstance(error, ServiceError) else TransientJobError.code
            available_at = self._clock.now() + self._policy.retry_delay(claim.attempt)
            self._record(
                lambda: self._store.schedule_retry(claim, code, available_at), claim.job_id
            )
        except ServiceError as error:
            log.warning("job %s failed: %r", claim.job_id, error)
            code = error.code
            self._record(lambda: self._store.finish_failed(claim, code), claim.job_id)
        except Exception:
            log.exception("job %s failed unexpectedly", claim.job_id)
            self._record(lambda: self._store.finish_failed(claim, INTERNAL_ERROR), claim.job_id)

    def _record(self, write, job_id: str) -> None:
        """A failed final write leaves the job to stale recovery."""
        try:
            outcome = write()
        except psycopg.Error:
            log.exception("job %s: could not record outcome; lease recovery will", job_id)
            return
        if outcome is None or outcome is False:
            log.warning("job %s lost before its outcome was recorded", job_id)
