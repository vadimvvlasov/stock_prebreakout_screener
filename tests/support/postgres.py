"""A throwaway PostgreSQL for tests: an env-provided server or a docker container."""

import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

SKIP_REASON = (
    "PostgreSQL is not available: set SCREENER_TEST_DATABASE_URL or install Docker "
    "(see issue #67)"
)
IMAGE = "postgres:16"


def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=False, capture_output=True, text=True, timeout=120)


def _wait_ready(url: str, seconds: float = 60.0) -> bool:
    """Startup poll only (the server is not up yet); not a timing assertion."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            psycopg.connect(url, connect_timeout=2).close()
            return True
        except psycopg.OperationalError:
            time.sleep(0.3)
    return False


@contextmanager
def postgres_server() -> Iterator[str | None]:
    """Yield a database URL, or ``None`` when no PostgreSQL can be had."""
    url = os.environ.get("SCREENER_TEST_DATABASE_URL")
    if url:
        yield url
        return
    if shutil.which("docker") is None:
        yield None
        return
    name = f"screener-test-{uuid.uuid4().hex[:8]}"
    started = _docker(
        "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=test",
        "-p", "127.0.0.1::5432", IMAGE,
    )
    if started.returncode != 0:
        yield None
        return
    try:
        port = _docker("port", name, "5432/tcp").stdout.split(":")[-1].strip()
        url = f"postgresql://postgres:test@127.0.0.1:{port}/postgres"
        yield url if _wait_ready(url) else None
    finally:
        _docker("rm", "-f", name)


def reset_schema(url: str) -> None:
    with psycopg.connect(url) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
