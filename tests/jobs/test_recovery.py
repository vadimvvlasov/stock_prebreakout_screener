from datetime import timedelta

import pytest

from screener.jobs.models import LEASE_EXPIRED, JobStatus
from screener.jobs.policy import JobPolicy
from tests.support.jobs import T0, TICK, enqueue_screener

POLICY = JobPolicy()
LEASE = POLICY.lease_timeout


def _recover(queue):
    return queue.recover_stale(LEASE, POLICY.retry_delay)


def _running(queue, **kwargs):
    enqueue_screener(queue, **kwargs)
    return queue.claim_next("w1").claim


def test_job_at_exactly_lease_timeout_is_not_recovered(queue, clock):
    claim = _running(queue)
    clock.advance(LEASE)
    assert _recover(queue) == 0
    assert queue.get(claim.job_id).status is JobStatus.RUNNING


def test_job_one_tick_past_lease_timeout_is_recovered(queue, clock):
    claim = _running(queue)
    clock.advance(LEASE + TICK)
    assert _recover(queue) == 1
    assert queue.get(claim.job_id).status is JobStatus.RETRYING


def test_recovered_job_gets_backoff_and_lease_expired_code(queue, clock):
    claim = _running(queue)
    clock.advance(LEASE + TICK)
    _recover(queue)
    job = queue.get(claim.job_id)
    assert job.available_at == clock.now() + timedelta(seconds=30)  # backoff(1) = 30 s
    assert (job.error_code, job.finished_at) == (LEASE_EXPIRED, None)


def test_recovery_on_last_attempt_fails_with_lease_expired(queue, clock):
    claim = _running(queue, max_attempts=1)
    clock.advance(LEASE + TICK)
    _recover(queue)
    job = queue.get(claim.job_id)
    assert (job.status, job.error_code, job.finished_at) == (
        JobStatus.FAILED, LEASE_EXPIRED, clock.now(),
    )


def test_stale_cancel_requested_job_becomes_cancelled(queue, clock):
    claim = _running(queue)
    queue.request_cancel(claim.job_id)
    clock.advance(LEASE + TICK)
    _recover(queue)
    job = queue.get(claim.job_id)
    assert (job.status, job.result_run_id, job.finished_at) == (
        JobStatus.CANCELLED, None, clock.now(),
    )


def test_fresh_heartbeat_job_is_never_recovered_even_when_slow(queue, clock):
    claim = _running(queue)
    clock.advance(LEASE)
    queue.heartbeat(claim)
    clock.advance(LEASE)  # a slow worker, but its last heartbeat is exactly one lease ago
    assert _recover(queue) == 0


@pytest.mark.parametrize("status_setup", ["queued", "retrying"])
def test_non_running_jobs_are_never_recovered(queue, clock, status_setup):
    enqueue_screener(queue)
    if status_setup == "retrying":
        claim = queue.claim_next("w").claim
        queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now())
    clock.advance(LEASE * 10)
    assert _recover(queue) == 0


def test_recovered_job_can_be_claimed_by_new_worker_after_backoff(queue, clock):
    claim = _running(queue)
    clock.advance(LEASE + TICK)
    _recover(queue)
    clock.advance(timedelta(seconds=30))
    again = queue.claim_next("w2").claim
    assert (again.job_id, again.attempt) == (claim.job_id, 2)


def test_old_worker_writes_are_fenced_after_recovery_and_reclaim(queue, clock):
    old = _running(queue)
    clock.advance(LEASE + TICK)
    _recover(queue)
    clock.advance(timedelta(seconds=30))
    queue.claim_next("w2")
    assert queue.heartbeat(old) is False
    assert queue.finish_failed(old, "INTERNAL_ERROR") is False
    assert queue.get(old.job_id).status is JobStatus.RUNNING
