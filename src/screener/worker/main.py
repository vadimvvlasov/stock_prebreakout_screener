"""Console script ``screener-worker``: run (default) or migrate."""

import argparse
import logging
import os
import signal
import socket
import sys
import threading
import uuid
from collections.abc import Sequence

from psycopg_pool import ConnectionPool

from screener.db.connection import connection_source
from screener.db.migrate import apply_migrations
from screener.jobs.clock import SystemClock
from screener.jobs.postgres_queue import PostgresJobQueue
from screener.services.handlers import build_production_handler_registry
from screener.worker.liveness import PostgresWorkerLiveness
from screener.worker.loop import Worker
from screener.worker.runner import JobRunner
from screener.worker.settings import WorkerSettings, WorkerSettingsError


def build_worker(settings: WorkerSettings, pool: ConnectionPool) -> Worker:
    clock = SystemClock()
    store = PostgresJobQueue(pool.connection, clock)
    # Real handlers arrive with #254; until then every claimed job fails
    # terminally with RUN_HANDLER_NOT_AVAILABLE. Synthetic handlers never go here.
    registry = build_production_handler_registry()
    runner = JobRunner(store, registry, settings.policy, clock)
    worker_id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    liveness = PostgresWorkerLiveness(pool.connection, clock)
    return Worker(store, runner, settings.policy, settings, worker_id, liveness)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="screener-worker")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="start the worker loop (default)")
    sub.add_parser("migrate", help="apply database migrations and exit")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = WorkerSettings.from_env(os.environ)
    except WorkerSettingsError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    logging.basicConfig(level="INFO", format="%(message)s")
    if args.command == "migrate":
        applied = apply_migrations(connection_source(settings.database_url))
        print(f"applied migrations: {applied}")
        return 0
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=settings.concurrency * 2 + 2,
        kwargs={"options": "-c timezone=UTC"},
        open=True,
    )
    try:
        build_worker(settings, pool).run(stop)
    finally:
        pool.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
