"""Schema of migrations 0003 to 0005: columns, constraints and immutability (task 69)."""

import uuid
from datetime import UTC, datetime

import psycopg
import pytest

NOW = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
SHA = "a" * 64


def _new_id() -> uuid.UUID:
    return uuid.uuid4()


def _profile(conn, owner="o", name="p") -> uuid.UUID:
    pid = _new_id()
    conn.execute(
        "INSERT INTO strategy_profiles (id, owner, name, created_at) VALUES (%s, %s, %s, %s)",
        (pid, owner, name, NOW),
    )
    return pid


def _version(conn, profile_id, version=1):
    conn.execute(
        "INSERT INTO strategy_profile_versions (profile_id, version, rule_set_version_id,"
        " execution_model_version_id, parameters, parameters_hash, created_at)"
        " VALUES (%s, %s, 'rs1', 'em1', '{}', 'h', %s)",
        (profile_id, version, NOW),
    )


def _run(conn) -> uuid.UUID:
    job_id, run_id = _new_id(), _new_id()
    conn.execute(
        "INSERT INTO jobs (id, type, status, params, params_hash, created_at, updated_at,"
        " available_at, max_attempts) VALUES (%s, 'screener', 'queued', '{}', 'h', %s, %s, %s, 3)",
        (job_id, NOW, NOW, NOW),
    )
    conn.execute(
        "INSERT INTO runs (id, type, job_id, created_at, request, provenance)"
        " VALUES (%s, 'screener', %s, %s, '{}', '{}')",
        (run_id, job_id, NOW),
    )
    return run_id


def _artifact(conn, run_id, kind="trades", sha=SHA, size=10):
    conn.execute(
        "INSERT INTO artifact_links (id, run_id, kind, path, sha256, size_bytes, created_at)"
        " VALUES (%s, %s, %s, 'runs/x/trades.parquet', %s, %s, %s)",
        (_new_id(), run_id, kind, sha, size, NOW),
    )


def _audit(conn):
    conn.execute(
        "INSERT INTO audit_events (occurred_at, actor, action, entity_type, entity_id, details)"
        " VALUES (%s, 'a', 'profile.create', 'profile', 'p1', '{}')",
        (NOW,),
    )


EXPECTED_COLUMNS = {
    "strategy_profiles": {
        "id": "uuid", "owner": "text", "name": "text", "created_at": "timestamp with time zone",
        "archived_at": "timestamp with time zone",
    },
    "strategy_profile_versions": {
        "profile_id": "uuid", "version": "integer", "rule_set_version_id": "text",
        "execution_model_version_id": "text", "parameters": "jsonb", "parameters_hash": "text",
        "created_at": "timestamp with time zone",
    },
    "artifact_links": {
        "id": "uuid", "run_id": "uuid", "kind": "text", "path": "text", "sha256": "text",
        "size_bytes": "bigint", "created_at": "timestamp with time zone",
    },
    "audit_events": {
        "id": "bigint", "occurred_at": "timestamp with time zone", "actor": "text",
        "action": "text", "entity_type": "text", "entity_id": "text", "request_id": "text",
        "details": "jsonb",
    },
}


@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_new_table_has_the_required_columns_and_types(db, table):
    with db() as conn:
        rows = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = %s",
            (table,),
        ).fetchall()
    assert dict(rows) == EXPECTED_COLUMNS[table]


def test_audit_events_request_id_is_nullable_and_others_are_not(db):
    with db() as conn:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'audit_events'"
            " AND is_nullable = 'YES'"
        ).fetchall()
    assert rows == [("request_id",)]


def test_profile_duplicate_owner_and_name_is_rejected(db):
    with db() as conn:
        _profile(conn, "o", "p")
    with pytest.raises(psycopg.errors.UniqueViolation), db() as conn:
        _profile(conn, "o", "p")


def test_profile_same_name_for_another_owner_is_accepted(db):
    with db() as conn:
        _profile(conn, "o1", "p")
        _profile(conn, "o2", "p")


def test_profile_version_duplicate_is_rejected(db):
    with db() as conn:
        pid = _profile(conn)
        _version(conn, pid, 1)
    with pytest.raises(psycopg.errors.UniqueViolation), db() as conn:
        _version(conn, pid, 1)


@pytest.mark.parametrize("version", [0, -1])
def test_profile_version_below_one_is_rejected(db, version):
    with db() as conn:
        pid = _profile(conn)
    with pytest.raises(psycopg.errors.CheckViolation), db() as conn:
        _version(conn, pid, version)


def test_profile_version_one_is_accepted(db):
    with db() as conn:
        _version(conn, _profile(conn), 1)


def test_profile_version_unknown_profile_is_rejected(db):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db() as conn:
        _version(conn, _new_id())


@pytest.mark.parametrize(
    "sha", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "", " " + "a" * 63, "a" * 64 + "\n"]
)
def test_artifact_sha256_not_64_lowercase_hex_is_rejected(db, sha):
    with db() as conn:
        run_id = _run(conn)
    with pytest.raises(psycopg.errors.CheckViolation), db() as conn:
        _artifact(conn, run_id, sha=sha)


def test_artifact_sha256_64_lowercase_hex_is_accepted(db):
    with db() as conn:
        _artifact(conn, _run(conn), sha="0123456789abcdef" * 4)


def test_artifact_negative_size_is_rejected(db):
    with db() as conn:
        run_id = _run(conn)
    with pytest.raises(psycopg.errors.CheckViolation), db() as conn:
        _artifact(conn, run_id, size=-1)


def test_artifact_zero_size_is_accepted(db):
    with db() as conn:
        _artifact(conn, _run(conn), size=0)


def test_artifact_duplicate_run_and_kind_is_rejected(db):
    with db() as conn:
        run_id = _run(conn)
        _artifact(conn, run_id, "trades")
    with pytest.raises(psycopg.errors.UniqueViolation), db() as conn:
        _artifact(conn, run_id, "trades")


def test_artifact_unknown_run_is_rejected(db):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db() as conn:
        _artifact(conn, _new_id())


def test_deleting_a_run_deletes_its_artifact_links(db):
    with db() as conn:
        run_id = _run(conn)
        _artifact(conn, run_id, "trades")
        _artifact(conn, run_id, "manifest")
    with db() as conn:
        conn.execute("DELETE FROM runs WHERE id = %s", (run_id,))
        assert conn.execute("SELECT count(*) FROM artifact_links").fetchone()[0] == 0


def test_deleting_a_profile_with_versions_is_refused(db):
    with db() as conn:
        pid = _profile(conn)
        _version(conn, pid)
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db() as conn:
        conn.execute("DELETE FROM strategy_profiles WHERE id = %s", (pid,))


def test_deleting_a_profile_without_versions_is_accepted(db):
    with db() as conn:
        pid = _profile(conn)
    with db() as conn:
        conn.execute("DELETE FROM strategy_profiles WHERE id = %s", (pid,))
        assert conn.execute("SELECT count(*) FROM strategy_profiles").fetchone()[0] == 0


def test_profile_row_can_be_archived(db):
    with db() as conn:
        pid = _profile(conn)
    with db() as conn:
        conn.execute("UPDATE strategy_profiles SET archived_at = %s WHERE id = %s", (NOW, pid))
        assert conn.execute("SELECT archived_at FROM strategy_profiles").fetchone() == (NOW,)


def test_profile_version_update_is_rejected(db):
    with db() as conn:
        pid = _profile(conn)
        _version(conn, pid)
    with pytest.raises(psycopg.errors.RestrictViolation), db() as conn:
        conn.execute("UPDATE strategy_profile_versions SET parameters_hash = 'x'")


def test_artifact_link_update_is_rejected(db):
    with db() as conn:
        _artifact(conn, _run(conn))
    with pytest.raises(psycopg.errors.RestrictViolation), db() as conn:
        conn.execute("UPDATE artifact_links SET size_bytes = 1")


def test_audit_event_update_is_rejected(db):
    with db() as conn:
        _audit(conn)
    with pytest.raises(psycopg.errors.RestrictViolation), db() as conn:
        conn.execute("UPDATE audit_events SET actor = 'b'")


def test_audit_event_delete_is_rejected(db):
    with db() as conn:
        _audit(conn)
    with pytest.raises(psycopg.errors.RestrictViolation), db() as conn:
        conn.execute("DELETE FROM audit_events")


def test_audit_event_insert_assigns_increasing_ids(db):
    with db() as conn:
        _audit(conn)
        _audit(conn)
        ids = [r[0] for r in conn.execute("SELECT id FROM audit_events ORDER BY id").fetchall()]
    assert ids[1] == ids[0] + 1
