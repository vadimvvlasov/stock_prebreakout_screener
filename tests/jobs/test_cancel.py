import uuid

import pytest

from screener.jobs.models import JobStatus
from screener.services.errors import RunNotFoundError
from tests.support.jobs import T0, TICK, enqueue_screener


def test_cancel_queued_job_ends_cancelled_at_once(queue, clock):
    job_id = enqueue_screener(queue)
    clock.advance(TICK)
    outcome = queue.request_cancel(job_id)
    job = queue.get(job_id)
    assert (job.status, job.finished_at, job.cancellation_requested_at) == (
        JobStatus.CANCELLED, T0 + TICK, T0 + TICK,
    )
    assert outcome.already_terminal is False


def test_cancel_retrying_job_ends_cancelled_at_once(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w").claim
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now())
    queue.request_cancel(claim.job_id)
    assert queue.get(claim.job_id).status is JobStatus.CANCELLED


def test_cancel_running_job_becomes_cancel_requested(queue):
    enqueue_screener(queue)
    claim = queue.claim_next("w").claim
    outcome = queue.request_cancel(claim.job_id)
    assert (outcome.job.status, outcome.already_terminal) == (JobStatus.CANCEL_REQUESTED, False)
    assert outcome.job.cancellation_requested_at == T0
    assert outcome.job.finished_at is None


def test_cancel_terminal_job_returns_unchanged_and_reports_terminal(queue):
    job_id = enqueue_screener(queue)
    queue.request_cancel(job_id)
    before = queue.get(job_id)
    outcome = queue.request_cancel(job_id)
    assert (outcome.already_terminal, outcome.job) == (True, before)


def test_cancel_unknown_job_raises_not_found(queue):
    with pytest.raises(RunNotFoundError):
        queue.request_cancel(str(uuid.uuid4()))


def test_cancel_requested_sees_other_connection_via_database(queue):
    enqueue_screener(queue)
    claim = queue.claim_next("w").claim
    assert queue.is_cancel_requested(claim) is False
    queue.request_cancel(claim.job_id)
    assert queue.is_cancel_requested(claim) is True
