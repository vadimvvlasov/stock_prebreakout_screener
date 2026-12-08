import threading
from datetime import timedelta

import pytest

from screener.jobs.models import JobStatus
from screener.services.models import ResultRef
from screener.worker.liveness import PostgresWorkerLiveness
from screener.worker.loop import Worker
from screener.worker.runner import JobRunner
from screener.worker.settings import WorkerSettings
from tests.support.jobs import T0, TICK, enqueue_screener
from tests.worker.conftest import QUIET, registry_of


def _worker(queue, clock, fn, **settings) -> Worker:
    runner = JobRunner(queue, registry_of(fn), QUIET, clock)
    config = WorkerSettings(database_url="unused", policy=QUIET, **settings)
    return Worker(queue, runner, QUIET, config, "worker-a")


@pytest.fixture
def gate():
    """Handlers block on it; always released at test end so no thread is left."""
    event = threading.Event()
    yield event
    event.set()


def _blocking(gate, started: list):
    def handler(params, ctx):
        started.append(ctx.job_id)
        assert gate.wait(timeout=10)
        return ResultRef(f"run-{ctx.job_id}", False)

    return handler


def test_concurrency_one_second_job_waits_until_first_ends(queue, clock, gate):
    started: list[str] = []
    worker = _worker(queue, clock, _blocking(gate, started))
    first = enqueue_screener(queue)
    clock.advance(TICK)
    second = enqueue_screener(queue)
    assert worker.tick() == 1
    assert worker.tick() == 0
    assert queue.get(second).status is JobStatus.QUEUED
    gate.set()
    assert worker.wait_idle(timeout=10)
    assert worker.tick() == 1
    assert worker.wait_idle(timeout=10)
    assert {queue.get(first).status, queue.get(second).status} == {JobStatus.SUCCEEDED}


def test_concurrency_two_runs_two_jobs_at_once(queue, clock, gate):
    started: list[str] = []
    worker = _worker(queue, clock, _blocking(gate, started), concurrency=2)
    enqueue_screener(queue)
    enqueue_screener(queue)
    enqueue_screener(queue)
    assert worker.tick() == 2
    assert worker.tick() == 0  # third job waits for a free slot


def test_tick_recovers_stale_job_and_new_worker_finishes_it(queue, clock):
    # An earlier worker claimed the job and then died: its connection closed, nothing finished.
    job_id = enqueue_screener(queue)
    queue.claim_next("dead-worker")
    worker = _worker(queue, clock, lambda p, c: ResultRef("run-1", False))
    assert worker.tick() == 0  # lease still valid: not recovered, not claimable
    assert queue.get(job_id).status is JobStatus.RUNNING
    clock.advance(QUIET.lease_timeout + TICK)
    worker.tick()  # recovers to retrying (backoff 30 s)
    clock.advance(timedelta(seconds=30))
    assert worker.tick() == 1
    worker.wait_idle(timeout=10)
    job = queue.get(job_id)
    assert (job.status, job.attempt, job.result_run_id) == (JobStatus.SUCCEEDED, 2, "run-1")


def test_abandoned_job_on_last_attempt_ends_failed_not_running(queue, clock):
    job_id = enqueue_screener(queue, max_attempts=1)
    queue.claim_next("dead-worker")
    worker = _worker(queue, clock, lambda p, c: ResultRef("x", False))
    clock.advance(QUIET.lease_timeout + TICK)
    worker.tick()
    job = queue.get(job_id)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "LEASE_EXPIRED")


def test_run_with_stop_already_set_claims_nothing(queue, clock):
    job_id = enqueue_screener(queue)
    stop = threading.Event()
    stop.set()
    _worker(queue, clock, lambda p, c: ResultRef("x", False)).run(stop)
    assert queue.get(job_id).status is JobStatus.QUEUED


def test_run_stops_claiming_after_stop_and_waits_for_running_job(queue, clock):
    stop = threading.Event()

    def handler(params, ctx):
        stop.set()  # a SIGTERM arrives while the job runs
        return ResultRef("run-1", False)

    first = enqueue_screener(queue)
    clock.advance(TICK)
    second = enqueue_screener(queue)
    _worker(queue, clock, handler, shutdown_grace=timedelta(seconds=10)).run(stop)
    assert (queue.get(first).status, queue.get(second).status) == (
        JobStatus.SUCCEEDED, JobStatus.QUEUED,
    )


def test_run_leaves_job_unfinished_when_grace_period_ends(queue, clock, gate):
    stop = threading.Event()
    started: list[str] = []

    def handler(params, ctx):
        stop.set()
        return _blocking(gate, started)(params, ctx)

    job_id = enqueue_screener(queue)
    _worker(queue, clock, handler, shutdown_grace=timedelta(milliseconds=50)).run(stop)
    assert queue.get(job_id).status is JobStatus.RUNNING  # left to stale recovery


def test_idle_loop_picks_up_job_that_arrives_later(queue, clock):
    stop = threading.Event()
    done = threading.Event()

    def handler(params, ctx):
        done.set()
        return ResultRef("run-1", False)

    worker = _worker(queue, clock, handler, poll_interval=timedelta(milliseconds=1))
    thread = threading.Thread(target=worker.run, args=(stop,))
    thread.start()
    job_id = enqueue_screener(queue)  # arrives while the loop is idle
    assert done.wait(timeout=10)
    stop.set()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert queue.get(job_id).status is JobStatus.SUCCEEDED


class _FailingLiveness:
    """Boundary fake: the database rejects liveness writes."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def beat(self, worker_id: str) -> None:
        self.calls.append(f"beat {worker_id}")
        raise ConnectionError("db down")

    def forget(self, worker_id: str) -> None:
        self.calls.append(f"forget {worker_id}")
        raise ConnectionError("db down")


def _live_worker(queue, clock, liveness) -> Worker:
    runner = JobRunner(queue, registry_of(lambda p, c: ResultRef("r", False)), QUIET, clock)
    config = WorkerSettings(database_url="unused", policy=QUIET)
    return Worker(queue, runner, QUIET, config, "worker-a", liveness)


def test_tick_records_liveness_beat_at_clock_time(db, queue, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    worker = _live_worker(queue, clock, liveness)
    clock.advance(timedelta(seconds=3))
    worker.tick()
    assert liveness.last_beat() == T0 + timedelta(seconds=3)


def test_tick_with_all_slots_busy_still_beats(db, queue, clock, gate):
    liveness = PostgresWorkerLiveness(db, clock)
    runner = JobRunner(queue, registry_of(_blocking(gate, [])), QUIET, clock)
    config = WorkerSettings(database_url="unused", policy=QUIET)
    worker = Worker(queue, runner, QUIET, config, "worker-a", liveness)
    enqueue_screener(queue)
    assert worker.tick() == 1
    clock.advance(timedelta(seconds=10))
    assert worker.tick() == 0  # the only slot is busy
    assert liveness.last_beat() == T0 + timedelta(seconds=10)


def test_run_removes_liveness_row_on_graceful_stop(db, queue, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    worker = _live_worker(queue, clock, liveness)
    worker.tick()
    assert liveness.last_beat() == T0
    stop = threading.Event()
    stop.set()
    worker.run(stop)
    assert liveness.last_beat() is None


def test_failing_liveness_beat_does_not_stop_tick(queue, clock):
    liveness = _FailingLiveness()
    worker = _live_worker(queue, clock, liveness)
    enqueue_screener(queue)
    assert worker.tick() == 1
    assert worker.wait_idle(timeout=10)
    stop = threading.Event()
    stop.set()
    worker.run(stop)
    assert liveness.calls == ["beat worker-a", "forget worker-a"]
