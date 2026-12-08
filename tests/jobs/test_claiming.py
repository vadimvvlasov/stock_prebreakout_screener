import threading
from datetime import timedelta

from screener.jobs.models import JobStatus
from tests.support.jobs import T0, TICK, enqueue_screener


def test_claim_sets_running_worker_attempt_and_timestamps(queue):
    job_id = enqueue_screener(queue)
    claimed = queue.claim_next("w1")
    job = queue.get(job_id)
    assert (claimed.claim.job_id, claimed.claim.attempt) == (job_id, 1)
    assert (job.status, job.worker_id, job.attempt) == (JobStatus.RUNNING, "w1", 1)
    assert job.started_at == job.heartbeat_at == T0


def test_claim_is_committed_before_handler_starts(queue, db):
    job_id = enqueue_screener(queue)
    queue.claim_next("w1")
    with db() as other_connection:
        row = other_connection.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()
    assert row == ("running",)


def test_claim_empty_queue_returns_none(queue):
    assert queue.claim_next("w1") is None


def test_claim_oldest_first_by_created_at_then_id(queue, clock):
    first = enqueue_screener(queue)
    clock.advance(TICK)
    second = enqueue_screener(queue)
    assert queue.claim_next("w").claim.job_id == first
    assert queue.claim_next("w").claim.job_id == second


def test_claim_same_created_at_orders_by_id(queue):
    ids = sorted(enqueue_screener(queue) for _ in range(3))  # same fake time for all
    claimed = [queue.claim_next("w").claim.job_id for _ in range(3)]
    assert claimed == ids


def test_running_job_is_not_claimed_again(queue):
    enqueue_screener(queue)
    queue.claim_next("w1")
    assert queue.claim_next("w2") is None


def test_retrying_job_with_future_available_at_is_not_claimed(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now() + timedelta(seconds=30))
    assert queue.claim_next("w2") is None


def test_retrying_job_is_claimed_at_exactly_available_at(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now() + timedelta(seconds=30))
    clock.advance(timedelta(seconds=30))
    assert queue.claim_next("w2").claim.attempt == 2


def test_second_attempt_keeps_first_started_at(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now())
    clock.advance(timedelta(seconds=5))
    queue.claim_next("w2")
    assert queue.get(claim.job_id).started_at == T0


def _claim_concurrently(queue, jobs: int, workers: int) -> list[str]:
    for _ in range(jobs):
        enqueue_screener(queue)
    barrier = threading.Barrier(workers)
    claimed: list[str] = []
    lock = threading.Lock()

    def work(name: str) -> None:
        barrier.wait()
        while (job := queue.claim_next(name)) is not None:
            with lock:
                claimed.append(job.claim.job_id)

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(workers)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return claimed


def test_two_workers_one_job_exactly_one_claims(queue):
    assert len(_claim_concurrently(queue, jobs=1, workers=2)) == 1


def test_many_jobs_many_workers_every_job_claimed_exactly_once(queue, db):
    claimed = _claim_concurrently(queue, jobs=20, workers=4)
    with db() as conn:
        total = conn.execute("SELECT count(*) FROM jobs WHERE attempt = 1").fetchone()[0]
    assert (len(claimed), len(set(claimed)), total) == (20, 20, 20)
