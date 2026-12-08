"""GET /jobs/{id}, POST /jobs/{id}/cancel and the worker moving runs to their
end states, against real PostgreSQL with synthetic handlers."""

import re
import uuid

import pytest

from screener.services.errors import InvalidRunParamsError, TransientJobError
from screener.services.handlers import raise_if_cancelled
from screener.services.models import RunType
from screener.services.results import ResultState
from tests.support.jobs import all_text
from tests.support.runs import (
    BACKTEST_BODY,
    SCREENER_BODY,
    PublishingHandler,
    candidate,
    harness,
)

SCREENER = "/api/v1/screener-runs"
JOB_FIELDS = {
    "id", "type", "status", "params_hash", "created_at", "started_at", "updated_at",
    "finished_at", "current_stage", "progress", "heartbeat_at", "attempt", "max_attempts",
    "result", "error", "cancellation_requested_at",
}
UTC_INSTANT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")


def _create(h, path=SCREENER, body=SCREENER_BODY) -> dict:
    return h.client.post(path, json=body).json()


def _job(h, job_id) -> dict:
    response = h.client.get(f"/api/v1/jobs/{job_id}")
    assert response.status_code == 200
    return response.json()


def test_queued_job_has_public_fields_only_and_null_progress(db, clock):
    h = harness(db, clock)
    job = _job(h, _create(h)["job_id"])
    assert set(job) == JOB_FIELDS
    assert (job["type"], job["status"], job["attempt"], job["max_attempts"]) == (
        "screener", "queued", 0, 3,
    )
    assert job["progress"] == {"completed": None, "total": None, "unit": None, "fraction_done": None}
    assert (job["result"], job["error"], job["current_stage"], job["started_at"]) == (None,) * 4
    assert UTC_INSTANT.match(job["created_at"])
    assert len(job["params_hash"]) == 64


def test_job_never_exposes_worker_id_or_params(db, clock):
    h = harness(db, clock)
    job_id = _create(h)["job_id"]
    h.queue.claim_next("secret-host-4242")
    text = h.client.get(f"/api/v1/jobs/{job_id}").text
    assert "secret-host-4242" not in text
    assert SCREENER_BODY["snapshot_id"] not in text
    assert "worker_id" not in text


@pytest.mark.parametrize(("completed", "total", "fraction"), [(1, 4, 0.25), (0, None, None), (0, 0, None)])
def test_progress_fraction_only_when_total_known(db, clock, completed, total, fraction):
    h = harness(db, clock)
    job_id = _create(h)["job_id"]
    claimed = h.queue.claim_next("w1")
    from screener.services.handlers import Progress

    h.queue.report_progress(claimed.claim, Progress(completed, total, "instruments"))
    progress = _job(h, job_id)["progress"]
    assert progress == {
        "completed": completed, "total": total, "unit": "instruments", "fraction_done": fraction,
    }


@pytest.mark.parametrize("job_id", ["not-a-uuid", str(uuid.uuid4())])
def test_unknown_job_is_404(db, clock, job_id):
    h = harness(db, clock)
    for response in (h.client.get(f"/api/v1/jobs/{job_id}"),
                     h.client.post(f"/api/v1/jobs/{job_id}/cancel")):
        assert (response.status_code, response.json()["code"]) == (404, "RESOURCE_NOT_FOUND")


# -- cancellation ------------------------------------------------------------------


def test_cancel_queued_job_is_200_cancelled(db, clock):
    h = harness(db, clock)
    job_id = _create(h)["job_id"]
    response = h.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancellation_requested_at"] is not None


def test_cancel_retrying_job_is_200_cancelled(db, clock):
    def flaky(ctx):
        raise TransientJobError

    h = harness(db, clock, make_handlers=lambda p: {
        RunType.SCREENER: PublishingHandler(lambda job: None, before=flaky)})
    job_id = _create(h)["job_id"]
    h.run_next()
    assert _job(h, job_id)["status"] == "retrying"
    assert h.client.post(f"/api/v1/jobs/{job_id}/cancel").json()["status"] == "cancelled"


def test_cancel_running_job_is_cancel_requested_and_repeatable(db, clock):
    h = harness(db, clock)
    job_id = _create(h)["job_id"]
    h.queue.claim_next("w1")
    first = h.client.post(f"/api/v1/jobs/{job_id}/cancel")
    second = h.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert (first.status_code, first.json()["status"]) == (200, "cancel_requested")
    assert (second.status_code, second.json()["status"]) == (200, "cancel_requested")
    assert second.json()["cancellation_requested_at"] == first.json()["cancellation_requested_at"]


@pytest.mark.parametrize("end", ["succeeded", "failed", "cancelled"])
def test_cancel_terminal_job_is_409_and_changes_nothing(db, clock, end):
    def before(ctx):
        if end == "failed":
            raise InvalidRunParamsError

    h = harness(db, clock, make_handlers=lambda p: {RunType.SCREENER: PublishingHandler(
        lambda job: p.publish_screener(job, [], synthetic=True), before=before)})
    job_id = _create(h)["job_id"]
    if end == "cancelled":
        h.client.post(f"/api/v1/jobs/{job_id}/cancel")
    else:
        h.run_next()
    before_job = _job(h, job_id)
    assert before_job["status"] == end
    response = h.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert (response.status_code, response.json()["code"]) == (409, "JOB_NOT_CANCELLABLE")
    assert _job(h, job_id) == before_job


# -- worker end states --------------------------------------------------------------


def test_worker_success_links_result_and_fills_summary(db, clock):
    h = harness(db, clock, candidates=[candidate("AAA"), candidate("BBB", state=ResultState.BREAKOUT_WATCH)])
    created = _create(h)
    h.run_next()
    job = _job(h, created["job_id"])
    assert job["status"] == "succeeded"
    assert job["result"] == {
        "resource_type": "screener_run",
        "run_id": created["run_id"],
        "url": f"/api/v1/screener-runs/{created['run_id']}",
    }
    assert job["error"] is None
    run = h.client.get(f"{SCREENER}/{created['run_id']}").json()
    assert run["status"] == "succeeded"
    assert run["counts_by_state"] == {
        "pre_breakout": 1, "breakout_watch": 1, "confirmed_breakout": 0, "not_candidate": 0,
    }
    assert run["evaluated"] == 2


def test_worker_failure_shows_code_only_and_results_are_409(db, clock):
    def boom(ctx):
        raise RuntimeError("/srv/secret/path exploded")

    h = harness(db, clock, make_handlers=lambda p: {
        RunType.SCREENER: PublishingHandler(lambda job: None, before=boom)})
    created = _create(h)
    h.run_next()
    job = _job(h, created["job_id"])
    assert (job["status"], job["error"], job["result"]) == ("failed", {"code": "INTERNAL_ERROR"}, None)
    assert "/srv/secret" not in all_text(job)
    run = h.client.get(f"{SCREENER}/{created['run_id']}")
    assert (run.status_code, run.json()["status"], run.json()["counts_by_state"]) == (200, "failed", None)
    response = h.client.get(f"{SCREENER}/{created['run_id']}/candidates")
    assert (response.status_code, response.json()["code"]) == (409, "RUN_NOT_COMPLETED")


def test_cancelled_job_late_result_is_never_readable(db, clock):
    """The handler publishes after cancel was requested: ADR-033 late result rule."""
    h = harness(db, clock, candidates=[candidate("AAA")])
    created = _create(h)
    job = h.queue.claim_next("w1")
    h.client.post(f"/api/v1/jobs/{created['job_id']}/cancel")
    ctx_job_id = job.claim.job_id
    ref = h.publisher.publish_screener(ctx_job_id, [candidate("AAA")], synthetic=True)
    h.queue.finish_succeeded(job.claim, ref)
    assert _job(h, created["job_id"])["status"] == "cancelled"
    run = h.client.get(f"{SCREENER}/{created['run_id']}").json()
    assert (run["status"], run["counts_by_state"], run["evaluated"]) == ("cancelled", None, None)
    response = h.client.get(f"{SCREENER}/{created['run_id']}/candidates")
    assert (response.status_code, response.json()["code"]) == (409, "RUN_NOT_COMPLETED")


def test_worker_cancel_at_checkpoint_ends_cancelled(db, clock):
    def cancel_then_check(ctx):
        h.client.post(f"/api/v1/jobs/{ctx.job_id}/cancel")
        raise_if_cancelled(ctx)

    h = harness(db, clock, make_handlers=lambda p: {
        RunType.SCREENER: PublishingHandler(lambda job: None, before=cancel_then_check)})
    created = _create(h)
    h.run_next()
    assert _job(h, created["job_id"])["status"] == "cancelled"
    assert h.client.get(f"{SCREENER}/{created['run_id']}").json()["status"] == "cancelled"


@pytest.mark.parametrize("status", ["queued", "running"])
def test_results_of_unfinished_run_are_409(db, clock, status):
    h = harness(db, clock)
    created = _create(h, "/api/v1/backtest-runs", BACKTEST_BODY)
    if status == "running":
        h.queue.claim_next("w1")
    base = f"/api/v1/backtest-runs/{created['run_id']}"
    for url in (f"{base}/trades", f"{base}/trades/some-id"):
        response = h.client.get(url)
        assert (response.status_code, response.json()["code"]) == (409, "RUN_NOT_COMPLETED")
    run = h.client.get(base).json()
    assert (run["status"], run["trade_count"], run["metrics"]) == (status, None, None)
