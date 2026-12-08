import threading
from datetime import timedelta

from screener.jobs.models import JobStatus
from screener.jobs.policy import JobPolicy
from screener.services.models import ResultRef
from screener.worker.heartbeat import Heartbeater
from screener.worker.runner import JobRunner
from tests.support.jobs import enqueue_screener
from tests.worker.conftest import registry_of


def test_beat_writes_heartbeat_at(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    clock.advance(timedelta(seconds=9))
    Heartbeater(claim, queue, timedelta(hours=1), threading.Event()).beat()
    assert queue.get(claim.job_id).heartbeat_at == clock.now()


def test_beat_on_lost_job_sets_lost_flag(queue, clock):
    enqueue_screener(queue)
    claim = queue.claim_next("w1").claim
    queue.finish_failed(claim, "INTERNAL_ERROR")
    lost = threading.Event()
    Heartbeater(claim, queue, timedelta(hours=1), lost).beat()
    assert lost.is_set()


def test_heartbeat_thread_beats_automatically_while_handler_runs(queue, clock):
    seen = {}
    policy = JobPolicy(heartbeat_interval=timedelta(milliseconds=5), lease_timeout=timedelta(hours=1))

    def handler(params, ctx):
        clock.advance(timedelta(seconds=30))  # the clock moves; only the thread can beat
        deadline_ticks = 4000
        while queue.get(ctx.job_id).heartbeat_at != clock.now() and deadline_ticks:
            threading.Event().wait(0.005)
            deadline_ticks -= 1
        seen["heartbeat_at"] = queue.get(ctx.job_id).heartbeat_at
        return ResultRef("r", False)

    job_id = enqueue_screener(queue)
    JobRunner(queue, registry_of(handler), policy, clock).run(queue.claim_next("w1"))
    assert seen["heartbeat_at"] == clock.now()
    assert queue.get(job_id).status is JobStatus.SUCCEEDED
