import pytest

from screener.jobs.postgres_queue import PostgresJobQueue
from tests.support.jobs import FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def queue(db, clock) -> PostgresJobQueue:
    return PostgresJobQueue(db, clock)
