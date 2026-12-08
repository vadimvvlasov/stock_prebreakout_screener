"""Worker liveness: a row per worker process in ``worker_heartbeats`` (ADR-037).

The worker loop records a beat at every tick; readiness reads the newest beat.
This is separate from job heartbeats, which prove ownership of one claimed job.
"""

from datetime import datetime
from typing import Protocol

from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock


class LivenessRecorder(Protocol):
    """What the worker loop needs to announce that it is alive."""

    def beat(self, worker_id: str) -> None: ...

    def forget(self, worker_id: str) -> None:
        """Remove the worker's row on a graceful stop."""
        ...


class PostgresWorkerLiveness:
    """Writes and reads ``worker_heartbeats``. Times come from the injected clock,
    never ``now()`` in SQL, like the job queue (ADR-033)."""

    def __init__(self, source: ConnectionSource, clock: Clock) -> None:
        self._source = source
        self._clock = clock

    def beat(self, worker_id: str) -> None:
        now = self._clock.now()
        with self._source() as conn:
            conn.execute(
                "INSERT INTO worker_heartbeats (worker_id, started_at, beat_at)"
                " VALUES (%s, %s, %s)"
                " ON CONFLICT (worker_id) DO UPDATE SET beat_at = EXCLUDED.beat_at",
                (worker_id, now, now),
            )

    def forget(self, worker_id: str) -> None:
        with self._source() as conn:
            conn.execute("DELETE FROM worker_heartbeats WHERE worker_id = %s", (worker_id,))

    def last_beat(self) -> datetime | None:
        """The newest beat of any worker; ``None`` when no worker ever beat."""
        with self._source() as conn:
            return conn.execute("SELECT max(beat_at) FROM worker_heartbeats").fetchone()[0]
