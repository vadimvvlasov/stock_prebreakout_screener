"""Idempotency-Key on run creation, against real PostgreSQL (two connections)."""

import json
import threading
from datetime import timedelta

import pytest

from screener.api.dependencies import current_owner
from tests.support.runs import BACKTEST_BODY, SCREENER_BODY, harness

SCREENER, BACKTEST = "/api/v1/screener-runs", "/api/v1/backtest-runs"


def _counts(db) -> tuple[int, int, int]:
    with db() as conn:
        return tuple(
            conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("runs", "jobs", "idempotency_keys")
        )


def _post(client, body, key=None, path=SCREENER):
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(path, json=body, headers=headers)


def test_same_key_same_payload_replays_original_with_current_status(db, clock):
    h = harness(db, clock)
    first = _post(h.client, SCREENER_BODY, "k1")
    h.queue.claim_next("w1")  # the job is now running
    clock.advance(timedelta(minutes=5))
    again = _post(h.client, SCREENER_BODY, "k1")
    assert again.status_code == 202
    original, replayed = first.json(), again.json()
    assert {k: replayed[k] for k in ("job_id", "run_id", "status_url", "created_at")} == {
        k: original[k] for k in ("job_id", "run_id", "status_url", "created_at")
    }
    assert again.headers["Location"] == first.headers["Location"]
    assert replayed["status"] == "running"
    assert _counts(db) == (1, 1, 1)


def test_payload_equality_ignores_key_order_and_whitespace(db, clock):
    h = harness(db, clock)
    first = _post(h.client, SCREENER_BODY, "k1").json()
    reordered = json.dumps(dict(reversed(list(SCREENER_BODY.items()))), indent=4)
    again = h.client.post(
        SCREENER,
        content=f"  {reordered}\n",
        headers={"Idempotency-Key": "k1", "Content-Type": "application/json"},
    )
    assert again.status_code == 202
    assert again.json()["run_id"] == first["run_id"]
    assert _counts(db) == (1, 1, 1)


def test_same_key_different_payload_is_409_and_changes_nothing(db, clock):
    h = harness(db, clock)
    _post(h.client, SCREENER_BODY, "k1")
    response = _post(h.client, SCREENER_BODY | {"as_of_date": "2026-01-01"}, "k1")
    assert (response.status_code, response.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert _counts(db) == (1, 1, 1)


def test_same_key_on_the_other_endpoint_is_a_conflict_not_a_replay(db, clock):
    h = harness(db, clock)
    _post(h.client, SCREENER_BODY, "k1")
    response = _post(h.client, BACKTEST_BODY, "k1", path=BACKTEST)
    assert (response.status_code, response.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert _counts(db) == (1, 1, 1)


def test_different_key_and_no_key_create_new_runs(db, clock):
    h = harness(db, clock)
    run_ids = {
        _post(h.client, SCREENER_BODY, "k1").json()["run_id"],
        _post(h.client, SCREENER_BODY, "k2").json()["run_id"],
        _post(h.client, SCREENER_BODY).json()["run_id"],
        _post(h.client, SCREENER_BODY).json()["run_id"],
    }
    assert len(run_ids) == 4
    assert _counts(db) == (4, 4, 2)


@pytest.mark.parametrize("key", ["", "x" * 256, "bad\x01key"])
def test_malformed_key_is_422_and_creates_nothing(db, clock, key):
    h = harness(db, clock)
    response = _post(h.client, SCREENER_BODY, key)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")
    assert response.json()["errors"][0]["location"] == "header.Idempotency-Key"
    assert _counts(db) == (0, 0, 0)


def test_key_of_255_printable_characters_is_accepted(db, clock):
    h = harness(db, clock)
    assert _post(h.client, SCREENER_BODY, "~" * 255).status_code == 202


@pytest.mark.parametrize(("age", "replayed"), [(timedelta(hours=24) - timedelta(seconds=1), True),
                                               (timedelta(hours=24), False)])
def test_record_expires_after_ttl_and_is_then_unknown(db, clock, age, replayed):
    h = harness(db, clock)
    first = _post(h.client, SCREENER_BODY, "k1").json()
    clock.advance(age)
    response = _post(h.client, SCREENER_BODY | {"as_of_date": "2026-01-01"}, "k1")
    if replayed:
        assert response.status_code == 409
    else:
        assert response.status_code == 202
        assert response.json()["run_id"] != first["run_id"]


def test_ttl_is_configurable(db, clock):
    h = harness(db, clock, idempotency_ttl=timedelta(minutes=10))
    _post(h.client, SCREENER_BODY, "k1")
    clock.advance(timedelta(minutes=10))
    assert _post(h.client, SCREENER_BODY | {"as_of_date": "2026-01-01"}, "k1").status_code == 202


def test_record_is_scoped_to_the_owner(db, clock):
    h = harness(db, clock)
    _post(h.client, SCREENER_BODY, "k1")
    h.client.app.dependency_overrides[current_owner] = lambda: "someone-else"
    response = _post(h.client, SCREENER_BODY | {"as_of_date": "2026-01-01"}, "k1")
    assert response.status_code == 202
    assert _counts(db) == (2, 2, 2)


def test_failure_after_job_insert_leaves_no_run_job_or_key(db, clock):
    from screener.jobs.postgres_queue import PostgresJobQueue

    queue = PostgresJobQueue(db, clock)

    def insert_then_fail(conn, run_type, params, now):
        queue.enqueue_in(conn, run_type, params, now=now)
        raise RuntimeError("injected failure after the job insert")

    h = harness(db, clock, insert_job=insert_then_fail)
    response = _post(h.client, SCREENER_BODY, "k1")
    assert (response.status_code, response.json()["code"]) == (500, "INTERNAL_ERROR")
    assert "injected" not in response.text
    assert _counts(db) == (0, 0, 0)


def test_concurrent_same_key_requests_create_exactly_one_run(db, clock):
    """Request A holds the key lock inside its transaction; request B (its own
    connection) is seen waiting on that advisory lock before A is released."""
    from screener.jobs.postgres_queue import PostgresJobQueue

    queue = PostgresJobQueue(db, clock)
    inside, release = threading.Event(), threading.Event()

    def insert_and_hold(conn, run_type, params, now):
        job_id = queue.enqueue_in(conn, run_type, params, now=now)
        if not inside.is_set():
            inside.set()
            assert release.wait(30)
        return job_id

    h = harness(db, clock, insert_job=insert_and_hold)
    results: dict[str, dict] = {}

    def request(name: str) -> None:
        response = _post(h.client, SCREENER_BODY, "same-key")
        results[name] = {**response.json(), "http": response.status_code}

    first = threading.Thread(target=request, args=("a",))
    first.start()
    assert inside.wait(30)
    second = threading.Thread(target=request, args=("b",))
    second.start()
    assert _wait_for_lock_waiter(db)
    release.set()
    first.join(30)
    second.join(30)
    assert results["a"]["http"] == results["b"]["http"] == 202
    assert results["a"]["run_id"] == results["b"]["run_id"]
    assert _counts(db) == (1, 1, 1)


def _wait_for_lock_waiter(db, seconds: float = 30.0) -> bool:
    """Poll pg_locks until one advisory lock request is waiting (not timing-based)."""
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with db() as conn:
            waiting = conn.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
            ).fetchone()[0]
        if waiting == 1:
            return True
        time.sleep(0.05)
    return False
