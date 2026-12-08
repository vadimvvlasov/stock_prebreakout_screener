from datetime import timedelta

import psycopg
import pytest

from screener.jobs.models import LEASE_EXPIRED, JobStatus
from screener.jobs.policy import JobPolicy
from screener.services.errors import (
    ExecutionModelNotFoundError,
    InvalidRunParamsError,
    RuleVersionNotFoundError,
    RunHandlerNotAvailableError,
    SnapshotInvalidError,
    SnapshotNotFoundError,
    TransientJobError,
)
from screener.services.handlers import (
    RunCancelled,
    build_production_handler_registry,
    raise_if_cancelled,
)
from screener.services.models import ResultRef, RunType
from screener.worker.runner import JobRunner
from tests.support.jobs import T0, TICK, enqueue_screener


def _raise(error):
    def handler(params, ctx):
        raise error

    return handler


def test_handler_result_marks_job_succeeded_with_result_link(run_one):
    job = run_one(lambda params, ctx: ResultRef("run-1", False))
    assert (job.status, job.result_run_id, job.result_synthetic) == (
        JobStatus.SUCCEEDED, "run-1", False,
    )
    assert job.finished_at == T0


def test_handler_receives_decoded_request_job_id_and_attempt(queue, make_runner):
    seen = {}

    def handler(params, ctx):
        seen.update(snapshot=params.snapshot_id, job_id=ctx.job_id, attempt=ctx.attempt)
        return ResultRef("r", False)

    job_id = enqueue_screener(queue)
    make_runner(handler).run(queue.claim_next("w1"))
    assert seen == {"snapshot": "snap-1", "job_id": job_id, "attempt": 1}


def test_progress_reported_by_handler_is_stored(run_one, queue):
    seen = {}

    def handler(params, ctx):
        ctx.report_progress(2, 5, "tickers")
        ctx.report_stage("scan")
        seen["mid"] = queue.get(ctx.job_id)
        return ResultRef("r", False)

    run_one(handler)
    mid = seen["mid"]
    assert (mid.progress_completed, mid.progress_total, mid.progress_unit, mid.current_stage) == (
        2, 5, "tickers", "scan",
    )


def test_transient_error_with_attempts_left_retries_after_backoff(run_one, clock):
    job = run_one(_raise(TransientJobError()))
    assert (job.status, job.error_code, job.attempt) == (JobStatus.RETRYING, "TRANSIENT_ERROR", 1)
    assert job.available_at == clock.now() + timedelta(seconds=30)  # backoff(1)


def test_database_connection_loss_in_handler_is_transient(run_one):
    job = run_one(_raise(psycopg.OperationalError("connection lost")))
    assert (job.status, job.error_code) == (JobStatus.RETRYING, "TRANSIENT_ERROR")


def test_transient_failures_exhaust_max_attempts_and_fail_with_last_code(queue, clock, make_runner):
    job_id = enqueue_screener(queue, max_attempts=3)
    runner = make_runner(_raise(TransientJobError()))
    for _ in range(3):
        clock.advance(timedelta(minutes=11))  # past the capped backoff
        runner.run(queue.claim_next("w1"))
    job = queue.get(job_id)
    assert (job.status, job.attempt, job.error_code) == (JobStatus.FAILED, 3, "TRANSIENT_ERROR")
    assert job.finished_at == clock.now()


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (InvalidRunParamsError(), "VALIDATION_ERROR"),
        (SnapshotNotFoundError(), "SNAPSHOT_NOT_FOUND"),
        (SnapshotInvalidError(), "SNAPSHOT_INVALID"),
        (RuleVersionNotFoundError(), "RULE_VERSION_NOT_FOUND"),
        (ExecutionModelNotFoundError(), "EXECUTION_MODEL_NOT_FOUND"),
        (RunHandlerNotAvailableError(), "RUN_HANDLER_NOT_AVAILABLE"),
        (RuntimeError("boom"), "INTERNAL_ERROR"),
    ],
)
def test_terminal_errors_fail_on_first_attempt_without_retry(run_one, error, code):
    job = run_one(_raise(error))
    assert (job.status, job.error_code, job.attempt) == (JobStatus.FAILED, code, 1)
    assert job.result_run_id is None


def test_job_type_without_handler_fails_terminally_with_not_available(queue, clock):
    job_id = enqueue_screener(queue)
    runner = JobRunner(queue, build_production_handler_registry(), JobPolicy(), clock)
    runner.run(queue.claim_next("w1"))
    job = queue.get(job_id)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "RUN_HANDLER_NOT_AVAILABLE")


def test_malformed_params_fail_with_validation_error(queue, make_runner):
    job_id = queue.enqueue(RunType.SCREENER, {"x": 1})
    make_runner(lambda p, c: ResultRef("r", False)).run(queue.claim_next("w1"))
    assert queue.get(job_id).error_code == "VALIDATION_ERROR"


def test_error_message_with_path_and_param_never_reaches_any_column(run_one, queue, db, caplog):
    secret_path, secret_value = "/home/vadim/secret/file.parquet", "snap-1"
    job = run_one(_raise(RuntimeError(f"cannot open {secret_path} for {secret_value} pw=hunter2")))
    with db() as conn:
        row = conn.execute("SELECT j::text FROM jobs j WHERE id = %s", (job.id,)).fetchone()[0]
    # the params legitimately hold "snap-1"; the path and the password must be nowhere
    assert secret_path not in row and "hunter2" not in row and "cannot open" not in row
    assert secret_path not in repr(queue.get(job.id))
    assert secret_path in caplog.text  # the full error goes to the log only


def test_checkpoint_cancel_ends_cancelled_with_finished_at_and_no_result(run_one, queue):
    def handler(params, ctx):
        queue.request_cancel(ctx.job_id)  # another connection asks for cancellation
        raise_if_cancelled(ctx)
        return ResultRef("never", False)

    job = run_one(handler)
    assert (job.status, job.finished_at, job.result_run_id) == (JobStatus.CANCELLED, T0, None)


def test_result_returned_after_cancel_request_is_not_linked(run_one, queue):
    def handler(params, ctx):
        queue.request_cancel(ctx.job_id)
        return ResultRef("late", False)

    job = run_one(handler)
    assert (job.status, job.result_run_id, job.result_synthetic) == (JobStatus.CANCELLED, None, None)


def test_handler_raising_run_cancelled_directly_ends_cancelled(run_one):
    assert run_one(_raise(RunCancelled())).status is JobStatus.CANCELLED


def test_lost_job_stops_at_next_checkpoint_and_writes_nothing(queue, clock, make_runner):
    policy = JobPolicy()
    states = {}

    def handler(params, ctx):
        # Another worker recovers this job while the handler is still going.
        clock.advance(policy.lease_timeout + TICK)
        queue.recover_stale(policy.lease_timeout, policy.retry_delay)
        try:
            ctx.heartbeat()
        finally:
            states["after_checkpoint"] = queue.get(ctx.job_id)
        return ResultRef("must-not-link", False)

    job_id = enqueue_screener(queue)
    make_runner(handler).run(queue.claim_next("w1"))
    job = queue.get(job_id)
    assert (job.status, job.error_code, job.result_run_id) == (
        JobStatus.RETRYING, LEASE_EXPIRED, None,
    )
    assert job == states["after_checkpoint"]  # nothing written after the loss


def test_cancel_check_after_loss_raises_so_handler_stops(queue, clock, make_runner):
    policy = JobPolicy()

    def handler(params, ctx):
        clock.advance(policy.lease_timeout + TICK)
        queue.recover_stale(policy.lease_timeout, policy.retry_delay)
        raise_if_cancelled(ctx)  # must raise JobLostError, not return False
        return ResultRef("must-not-link", False)

    job_id = enqueue_screener(queue)
    make_runner(handler).run(queue.claim_next("w1"))
    assert queue.get(job_id).result_run_id is None


def test_published_result_keyed_by_job_id_is_stored_once_across_retry(queue, clock, make_runner):
    published: dict[str, str] = {}

    def handler(params, ctx):
        published.setdefault(ctx.job_id, f"result-of-{ctx.job_id}")  # publish keyed by job_id
        if ctx.attempt == 1:
            raise TransientJobError  # crash after publishing
        return ResultRef(published[ctx.job_id], False)

    job_id = enqueue_screener(queue)
    runner = make_runner(handler)
    runner.run(queue.claim_next("w1"))
    clock.advance(timedelta(minutes=1))
    runner.run(queue.claim_next("w1"))
    assert (list(published), queue.get(job_id).status) == ([job_id], JobStatus.SUCCEEDED)
