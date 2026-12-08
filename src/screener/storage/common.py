"""Shared helpers: database error translation, uuid parsing, row fetching."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row

from screener.services.errors import JobQueueUnavailableError


@contextmanager
def unavailable_on_connection_loss() -> Iterator[None]:
    """A lost or refused connection is ``JOB_QUEUE_UNAVAILABLE`` (503), with no
    driver text attached."""
    try:
        yield
    except psycopg.OperationalError:
        raise JobQueueUnavailableError from None


def parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except (ValueError, AttributeError, TypeError):
        return None


def fetch_one(conn: Connection, sql: str, params) -> dict | None:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchone()


def fetch_all(conn: Connection, sql: str, params) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC)
