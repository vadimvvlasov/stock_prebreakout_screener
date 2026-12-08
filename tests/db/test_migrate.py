import psycopg
import pytest

from screener.db.connection import connection_source
from screener.db.migrate import (
    Migration,
    MigrationError,
    apply_migrations,
    load_migrations,
)


def _tables(source) -> set[str]:
    with source() as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
    return {r[0] for r in rows}


def test_load_migrations_ships_0001_jobs_in_order():
    migrations = load_migrations()
    assert migrations[0].version == 1
    assert migrations[0].name == "jobs"


def test_load_migrations_ships_0001_to_0006_without_gaps():
    assert [(m.version, m.name) for m in load_migrations()] == [
        (1, "jobs"), (2, "runs"), (3, "strategy_profiles"), (4, "artifact_links"),
        (5, "audit_events"), (6, "worker_heartbeats"),
    ]


def test_apply_migrations_first_run_creates_all_tables(blank_db_url):
    source = connection_source(blank_db_url)
    assert apply_migrations(source) == [1, 2, 3, 4, 5, 6]
    assert _tables(source) == {
        "schema_version", "jobs", "runs", "screener_candidates", "backtest_trades",
        "idempotency_keys", "strategy_profiles", "strategy_profile_versions",
        "artifact_links", "audit_events", "worker_heartbeats",
    }


def test_apply_migrations_lists_versions_1_to_6_with_names(blank_db_url):
    source = connection_source(blank_db_url)
    apply_migrations(source)
    with source() as conn:
        rows = conn.execute("SELECT version, name FROM schema_version ORDER BY version").fetchall()
    assert rows == [
        (1, "jobs"), (2, "runs"), (3, "strategy_profiles"), (4, "artifact_links"),
        (5, "audit_events"), (6, "worker_heartbeats"),
    ]


def test_apply_migrations_at_version_2_applies_only_3_to_6(blank_db_url):
    source = connection_source(blank_db_url)
    assert apply_migrations(source, load_migrations()[:2]) == [1, 2]
    assert apply_migrations(source) == [3, 4, 5, 6]


def test_apply_migrations_second_run_changes_nothing(blank_db_url):
    source = connection_source(blank_db_url)
    apply_migrations(source)
    with source() as conn:
        before = conn.execute("SELECT version, name, applied_at FROM schema_version").fetchall()
    assert apply_migrations(source) == []
    with source() as conn:
        after = conn.execute("SELECT version, name, applied_at FROM schema_version").fetchall()
    assert after == before


def test_failed_migration_leaves_no_half_applied_state(blank_db_url):
    source = connection_source(blank_db_url)
    apply_migrations(source)
    broken = Migration(7, "broken", "CREATE TABLE half_done (x int); SELECT 1/0;")
    with pytest.raises(psycopg.errors.DivisionByZero):
        apply_migrations(source, [*load_migrations(), broken])
    with source() as conn:
        versions = conn.execute("SELECT version FROM schema_version").fetchall()
    assert sorted(versions) == [(1,), (2,), (3,), (4,), (5,), (6,)]
    assert "half_done" not in _tables(source)


def test_load_migrations_duplicate_version_raises(tmp_path):
    (tmp_path / "0001_a.sql").write_text("SELECT 1;")
    (tmp_path / "0001_b.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)


def test_load_migrations_bad_file_name_raises(tmp_path):
    (tmp_path / "jobs.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError):
        load_migrations(tmp_path)


def test_worker_heartbeats_rejects_second_row_for_same_worker(db):
    with db() as conn:
        conn.execute(
            "INSERT INTO worker_heartbeats VALUES ('w1', '2026-01-05Z', '2026-01-05Z')"
        )
    with pytest.raises(psycopg.errors.UniqueViolation), db() as conn:
        conn.execute(
            "INSERT INTO worker_heartbeats VALUES ('w1', '2026-01-06Z', '2026-01-06Z')"
        )
