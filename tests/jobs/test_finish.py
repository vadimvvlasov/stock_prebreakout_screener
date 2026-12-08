from datetime import timedelta

import pytest

from screener.jobs.models import Claim, JobStatus
from screener.services.handlers import Progress
from screener.services.models import ResultRef
from tests.support.jobs import T0, TICK, enqueue_screener


def _running(queue, **kwargs) -> Claim:
    enqueue_screener(queue, **kwargs)
    return queue.claim_next("w1").claim


def test_succeeded_sets_status_result_flag_and_finished_at(queue, clock):
    claim = _running(queue)
    clock.advance(TICK)
    assert queue.finish_succeeded(claim, ResultRef("run-9", True)) is JobStatus.SUCCEEDED
    job = queue.get(claim.job_id)
    assert (job.status, job.result_run_id, job.result_synthetic, job.finished_at) == (
        JobStatus.SUCCEEDED, "run-9", True, T0 + TICK,
    )


def test_result_after_cancel_requested_ends_cancelled_without_result_link(queue):
    claim = _running(queue)
    queue.request_cancel(claim.job_id)
    assert queue.finish_succeeded(claim, ResultRef("run-9", False)) is JobStatus.CANCELLED
    job = queue.get(claim.job_id)
    assert (job.status, job.result_run_id, job.result_synthetic) == (JobStatus.CANCELLED, None, None)
    assert job.finished_at == T0


def test_finish_cancelled_has_finished_at_and_no_result(queue):
    claim = _running(queue)
    queue.request_cancel(claim.job_id)
    assert queue.finish_cancelled(claim) is True
    job = queue.get(claim.job_id)
    assert (job.status, job.finished_at, job.result_run_id) == (JobStatus.CANCELLED, T0, None)


def test_failed_job_has_code_and_no_result_link(queue):
    claim = _running(queue)
    queue.finish_failed(claim, "SNAPSHOT_NOT_FOUND")
    job = queue.get(claim.job_id)
    assert (job.status, job.error_code, job.result_run_id) == (
        JobStatus.FAILED, "SNAPSHOT_NOT_FOUND", None,
    )


def test_retry_with_attempts_left_sets_retrying_available_at_and_keeps_code(queue, clock):
    claim = _running(queue)
    at = clock.now() + timedelta(seconds=30)
    queue.schedule_retry(claim, "TRANSIENT_ERROR", at)
    job = queue.get(claim.job_id)
    assert (job.status, job.available_at, job.error_code, job.finished_at) == (
        JobStatus.RETRYING, at, "TRANSIENT_ERROR", None,
    )


def test_retry_on_last_attempt_fails_with_the_last_code(queue, clock):
    claim = _running(queue, max_attempts=1)
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now())
    job = queue.get(claim.job_id)
    assert (job.status, job.error_code, job.finished_at) == (
        JobStatus.FAILED, "TRANSIENT_ERROR", T0,
    )


def test_retry_while_cancel_requested_ends_cancelled(queue, clock):
    claim = _running(queue)
    queue.request_cancel(claim.job_id)
    queue.schedule_retry(claim, "TRANSIENT_ERROR", clock.now())
    assert queue.get(claim.job_id).status is JobStatus.CANCELLED


def test_heartbeat_updates_heartbeat_at(queue, clock):
    claim = _running(queue)
    clock.advance(timedelta(seconds=7))
    assert queue.heartbeat(claim) is True
    assert queue.get(claim.job_id).heartbeat_at == T0 + timedelta(seconds=7)


def test_stage_report_is_stored(queue):
    claim = _running(queue)
    queue.report_stage(claim, "scanning")
    assert queue.get(claim.job_id).current_stage == "scanning"


@pytest.mark.parametrize("field", ["worker_id", "attempt"])
def test_writes_with_wrong_worker_or_attempt_match_nothing(queue, field):
    claim = _running(queue)
    other = Claim(
        claim.job_id,
        "intruder" if field == "worker_id" else claim.worker_id,
        claim.attempt + (1 if field == "attempt" else 0),
    )
    results = (
        queue.heartbeat(other),
        queue.report_progress(other, Progress(1, 2, "x")),
        queue.finish_succeeded(other, ResultRef("r", False)),
        queue.finish_failed(other, "INTERNAL_ERROR"),
        queue.finish_cancelled(other),
        queue.schedule_retry(other, "TRANSIENT_ERROR", T0),
        queue.is_cancel_requested(other),
    )
    assert results == (False, False, None, False, False, False, None)
    job = queue.get(claim.job_id)
    assert (job.status, job.result_run_id, job.progress_completed) == (JobStatus.RUNNING, None, None)


def test_writes_after_finish_are_fenced_by_status(queue):
    claim = _running(queue)
    queue.finish_failed(claim, "INTERNAL_ERROR")
    assert queue.finish_succeeded(claim, ResultRef("r", False)) is None
    assert queue.get(claim.job_id).result_run_id is None
