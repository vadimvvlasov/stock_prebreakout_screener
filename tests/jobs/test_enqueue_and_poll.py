import uuid
from datetime import timedelta

from screener.jobs.models import JobStatus
from screener.services.handlers import Progress
from screener.services.models import RunType
from tests.support.jobs import BACKTEST_PARAMS, SCREENER_PARAMS, T0, enqueue_screener


def test_enqueue_creates_queued_job_with_attempt_zero(queue):
    job = queue.get(enqueue_screener(queue))
    assert (job.status, job.attempt, job.max_attempts) == (JobStatus.QUEUED, 0, 3)


def test_get_returns_the_full_record(queue):
    job_id = queue.enqueue(RunType.BACKTEST, BACKTEST_PARAMS, max_attempts=5)
    job = queue.get(job_id)
    assert (job.id, job.type, job.params, job.max_attempts) == (
        job_id, RunType.BACKTEST, BACKTEST_PARAMS, 5,
    )
    assert job.created_at == job.updated_at == job.available_at == T0
    assert job.created_at.utcoffset() == timedelta(0)


def test_get_unknown_id_returns_none_and_never_another_job(queue):
    enqueue_screener(queue)
    assert queue.get(str(uuid.uuid4())) is None


def test_get_malformed_id_returns_none(queue):
    assert queue.get("not-a-uuid") is None


def test_enqueue_same_params_different_key_order_same_hash(queue):
    first = queue.get(queue.enqueue(RunType.SCREENER, SCREENER_PARAMS))
    reordered = dict(reversed(list(SCREENER_PARAMS.items())))
    second = queue.get(queue.enqueue(RunType.SCREENER, reordered))
    assert first.params_hash == second.params_hash


def test_progress_fields_are_null_before_first_report(queue):
    job = queue.get(enqueue_screener(queue))
    assert (job.progress_completed, job.progress_total, job.progress_unit) == (None, None, None)


def test_progress_fields_stay_null_after_claim_until_reported(queue):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    job = queue.get(claim.job_id)
    assert (job.progress_completed, job.progress_total, job.progress_unit) == (None, None, None)


def test_reported_progress_is_stored_exactly(queue):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    assert queue.report_progress(claim, Progress(3, None, "tickers"))
    job = queue.get(claim.job_id)
    assert (job.progress_completed, job.progress_total, job.progress_unit) == (3, None, "tickers")


def test_retry_attempt_starts_with_progress_cleared(queue, clock):
    enqueue_screener(queue)
    first = queue.claim_next("w1").claim
    queue.report_progress(first, Progress(3, 9, "tickers"))
    queue.schedule_retry(first, "TRANSIENT_ERROR", clock.now())
    queue.claim_next("w2")
    assert queue.get(first.job_id).progress_completed is None


def test_status_after_enqueue_is_never_done(queue):
    assert queue.get(enqueue_screener(queue)).status.value != "done"
