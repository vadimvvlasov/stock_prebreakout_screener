import pytest

from screener.db.connection import ConnectionSource, connection_source
from screener.db.migrate import apply_migrations
from tests.support.postgres import SKIP_REASON, postgres_server, reset_schema


@pytest.fixture(scope="session")
def postgres_url():
    with postgres_server() as url:
        yield url


@pytest.fixture
def blank_db_url(postgres_url) -> str:
    """A database with an empty schema (no migrations applied)."""
    if postgres_url is None:
        pytest.skip(SKIP_REASON)
    reset_schema(postgres_url)
    return postgres_url


@pytest.fixture
def db(blank_db_url) -> ConnectionSource:
    """A connection source on a clean, fully migrated schema."""
    source = connection_source(blank_db_url)
    apply_migrations(source)
    return source


@pytest.fixture
def clock():
    from tests.support.jobs import FakeClock

    return FakeClock()


@pytest.fixture
def queue(db, clock):
    from screener.jobs.postgres_queue import PostgresJobQueue

    return PostgresJobQueue(db, clock)
