"""Automatic heartbeat: a daemon thread beating at the configured interval."""

import logging
import threading
from datetime import timedelta
from typing import Self

from screener.jobs.models import Claim
from screener.jobs.ports import JobWorkerStore

log = logging.getLogger("screener.worker")


class Heartbeater:
    """Context manager. Sets ``lost`` when a beat matches no row; a database
    error is left to the next beat (the lease absorbs short outages)."""

    def __init__(
        self,
        claim: Claim,
        store: JobWorkerStore,
        interval: timedelta,
        lost: threading.Event,
    ) -> None:
        self._claim = claim
        self._store = store
        self._interval = interval.total_seconds()
        self._lost = lost
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def beat(self) -> None:
        try:
            if not self._store.heartbeat(self._claim):
                self._lost.set()
        except Exception:  # keep beating; the lease decides
            log.warning("heartbeat for job %s failed", self._claim.job_id, exc_info=True)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.beat()

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._stop.set()
        self._thread.join()
