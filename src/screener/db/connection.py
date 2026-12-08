"""Connection sources: a callable giving a context manager around a connection.

Leaving the ``with`` block commits (or rolls back on error), so each use is one
short transaction. ``psycopg_pool.ConnectionPool.connection`` has this shape too.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager

import psycopg

ConnectionSource = Callable[[], AbstractContextManager[psycopg.Connection]]


def connection_source(url: str) -> ConnectionSource:
    """A source that opens (and closes) one UTC-session connection per use."""

    def open_connection() -> AbstractContextManager[psycopg.Connection]:
        return psycopg.connect(url, options="-c timezone=UTC")

    return open_connection
