"""Plain-SQL migration runner: numbered files, each applied in one transaction."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable

from screener.db.connection import ConnectionSource

_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
_LOCK_KEY = 6_700_067  # pg_advisory_xact_lock key: one runner at a time


class MigrationError(Exception):
    """The migration files are malformed (bad name, duplicate version)."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def load_migrations(directory: Traversable | None = None) -> list[Migration]:
    directory = directory or files("screener.db") / "migrations"
    found: dict[int, Migration] = {}
    for entry in directory.iterdir():
        if not entry.name.endswith(".sql"):
            continue
        match = _FILE.match(entry.name)
        if match is None:
            raise MigrationError(f"bad migration file name: {entry.name}")
        version = int(match.group(1))
        if version in found:
            raise MigrationError(f"duplicate migration version {version}")
        found[version] = Migration(version, match.group(2), entry.read_text(encoding="utf-8"))
    return [found[version] for version in sorted(found)]


def apply_migrations(
    source: ConnectionSource, migrations: Sequence[Migration] | None = None
) -> list[int]:
    """Apply the missing migrations in order; return the versions applied now.

    Each migration and its ``schema_version`` row share one transaction, so a
    failure leaves nothing half-applied. Applied versions are skipped.
    """
    applied_now: list[int] = []
    for migration in migrations if migrations is not None else load_migrations():
        if _apply_one(source, migration):
            applied_now.append(migration.version)
    return applied_now


def _apply_one(source: ConnectionSource, migration: Migration) -> bool:
    with source() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        if migration.version in _applied_versions(conn):
            return False
        conn.execute(migration.sql.encode())
        conn.execute(
            "INSERT INTO schema_version (version, name) VALUES (%s, %s)",
            (migration.version, migration.name),
        )
        return True


def _applied_versions(conn) -> set[int]:
    if conn.execute("SELECT to_regclass('schema_version')").fetchone()[0] is None:
        return set()
    rows = conn.execute("SELECT version FROM schema_version").fetchall()
    return {row[0] for row in rows}
