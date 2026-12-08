"""Fakes and helpers for job queue tests."""

from datetime import UTC, datetime, timedelta

from screener.jobs.clock import Clock
from screener.jobs.models import JobRecord
from screener.jobs.params import encode_request
from screener.services.models import BacktestRunRequest, RunType, ScreenerRunRequest

T0 = datetime(2026, 1, 5, 12, 0, 0, tzinfo=UTC)
TICK = timedelta(microseconds=1)
SCREENER_PARAMS = encode_request(
    ScreenerRunRequest("snap-1", "rules-1", datetime(2026, 1, 2).date())
)
BACKTEST_PARAMS = encode_request(
    BacktestRunRequest(
        "snap-1", "rules-1", "exec-1", datetime(2020, 1, 1).date(), datetime(2021, 1, 1).date()
    )
)


class FakeClock(Clock):
    def __init__(self, start: datetime = T0) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta


def enqueue_screener(queue, **kwargs) -> str:
    return queue.enqueue(RunType.SCREENER, SCREENER_PARAMS, **kwargs)


def all_text(job: JobRecord) -> str:
    """Every column of a record as one string, for leak checks."""
    return repr(job)
