"""Readiness probes over PostgreSQL (#271, ADR-037).

Each probe opens its own short connection (not the API pool, which may wait for
a free slot or hand out a dead connection) and is bounded by ``BoundedProbe``.
"""

import logging
import math
import threading
from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Protocol

import psycopg

from screener.api.health import HealthProbe, State, UnknownProbe
from screener.api.settings import Settings
from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock, SystemClock
from screener.worker.liveness import PostgresWorkerLiveness

log = logging.getLogger("screener.server.probes")

# libpq ignores connect_timeout values below 2 seconds.
_MIN_CONNECT_TIMEOUT_SECONDS = 2


class ProbeTimeoutError(Exception):
    """A probe did not answer within its bound."""


class LastBeatReader(Protocol):
    def last_beat(self) -> datetime | None: ...


def probe_source(url: str, timeout: timedelta) -> ConnectionSource:
    """One fresh connection per use, with connect and statement timeouts."""
    seconds = timeout.total_seconds()
    connect_timeout = max(_MIN_CONNECT_TIMEOUT_SECONDS, math.ceil(seconds))
    options = f"-c timezone=UTC -c statement_timeout={int(seconds * 1000)}"

    def open_connection() -> AbstractContextManager[psycopg.Connection]:
        return psycopg.connect(url, connect_timeout=connect_timeout, options=options)

    return open_connection


class DatabaseProbe:
    """``ready`` when a ``SELECT 1`` round trip succeeds; any error propagates
    and the health router reports ``unavailable``."""

    name = "database"

    def __init__(self, source: ConnectionSource) -> None:
        self._source = source

    def check(self) -> State:
        with self._source() as conn:
            conn.execute("SELECT 1").fetchone()
        return State.READY


def worker_state(last_beat: datetime | None, now: datetime, stale_after: timedelta) -> State:
    """No beat ever, or the newest beat older than ``stale_after``, is degraded.
    Exactly at the threshold is still ready (as with the job lease, ADR-033)."""
    if last_beat is None or now - last_beat > stale_after:
        return State.DEGRADED
    return State.READY


class WorkerProbe:
    """Worker liveness from the newest heartbeat row. When the database cannot
    be read the worker state cannot be told, so it is ``unknown``; the database
    probe reports the outage."""

    name = "worker"

    def __init__(self, beats: LastBeatReader, clock: Clock, stale_after: timedelta) -> None:
        self._beats = beats
        self._clock = clock
        self._stale_after = stale_after

    def check(self) -> State:
        try:
            last = self._beats.last_beat()
        except psycopg.Error as error:
            log.warning("worker liveness unreadable: %s", type(error).__name__)
            return State.UNKNOWN
        return worker_state(last, self._clock.now(), self._stale_after)


class BoundedProbe:
    """Runs the wrapped probe on a daemon thread and gives up after ``timeout``:
    a hung check raises ``ProbeTimeoutError`` (reported ``unavailable``) and is
    left to finish or die on its own thread."""

    def __init__(self, probe: HealthProbe, timeout: timedelta) -> None:
        self.name = probe.name
        self._probe = probe
        self._timeout = timeout.total_seconds()

    def check(self) -> State:
        outcome: list[State | BaseException] = []

        def target() -> None:
            try:
                outcome.append(self._probe.check())
            except BaseException as error:  # noqa: BLE001 - re-raised on the caller thread
                outcome.append(error)

        thread = threading.Thread(target=target, name=f"probe-{self.name}", daemon=True)
        thread.start()
        thread.join(self._timeout)
        if not outcome:
            raise ProbeTimeoutError
        if isinstance(outcome[0], BaseException):
            raise outcome[0]
        return outcome[0]


def production_probes(settings: Settings, clock: Clock | None = None) -> Sequence[HealthProbe]:
    """Without ``SCREENER_DATABASE_URL`` neither component can be checked: both
    stay ``unknown``."""
    if settings.database_url is None:
        return [UnknownProbe("database"), UnknownProbe("worker")]
    timeout = timedelta(seconds=settings.health_probe_timeout_seconds)
    source = probe_source(settings.database_url, timeout)
    clock = clock or SystemClock()
    stale_after = timedelta(seconds=settings.worker_stale_after_seconds)
    return [
        BoundedProbe(DatabaseProbe(source), timeout),
        BoundedProbe(WorkerProbe(PostgresWorkerLiveness(source, clock), clock, stale_after), timeout),
    ]
