from datetime import timedelta

import pytest

from screener.jobs.policy import JobPolicy
from screener.services.models import ResultRef, RunType
from screener.worker.runner import JobRunner
from tests.support.jobs import enqueue_screener
from tests.support.services import SyntheticAllowedRegistry

# A heartbeat interval far beyond any test, so only explicit ctx.heartbeat() writes happen.
QUIET = JobPolicy(heartbeat_interval=timedelta(hours=1), lease_timeout=timedelta(hours=2))


class FuncHandler:
    """Test-only handler (synthetic) that runs the given function."""

    synthetic = True

    def __init__(self, fn):
        self._fn = fn

    def execute(self, params, ctx) -> ResultRef:
        return self._fn(params, ctx)


def registry_of(fn) -> SyntheticAllowedRegistry:
    registry = SyntheticAllowedRegistry()
    registry.register(RunType.SCREENER, FuncHandler(fn))
    return registry


@pytest.fixture
def make_runner(queue, clock):
    def make(fn, policy: JobPolicy = QUIET) -> JobRunner:
        return JobRunner(queue, registry_of(fn), policy, clock)

    return make


@pytest.fixture
def run_one(queue, make_runner):
    """Enqueue one screener job, run it once with ``fn``, return its record."""

    def run(fn, **enqueue_kwargs):
        job_id = enqueue_screener(queue, **enqueue_kwargs)
        make_runner(fn).run(queue.claim_next("w1"))
        return queue.get(job_id)

    return run
