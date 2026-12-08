import pytest

from screener.services.errors import JobNotCancellableError, JobNotFoundError
from screener.services.jobs import JobService
from screener.services.ports import CancelResult


class FakeJobStore:
    def __init__(self, job=None, cancel=None) -> None:
        self._job, self._cancel = job, cancel

    def get(self, job_id):
        return self._job

    def request_cancel(self, job_id):
        return self._cancel


def test_unknown_job_raises_not_found():
    with pytest.raises(JobNotFoundError):
        JobService(FakeJobStore()).get("x")
    with pytest.raises(JobNotFoundError):
        JobService(FakeJobStore()).cancel("x")


def test_cancel_of_terminal_job_raises_not_cancellable():
    with pytest.raises(JobNotCancellableError) as caught:
        JobService(FakeJobStore(cancel=CancelResult("job", already_terminal=True))).cancel("x")
    assert caught.value.code == "JOB_NOT_CANCELLABLE"


def test_cancel_returns_the_updated_job():
    assert JobService(FakeJobStore(cancel=CancelResult("job", False))).cancel("x") == "job"
