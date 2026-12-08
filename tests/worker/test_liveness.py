from datetime import timedelta

from screener.worker.liveness import PostgresWorkerLiveness
from tests.support.jobs import T0


def _rows(db):
    with db() as conn:
        return conn.execute(
            "SELECT worker_id, started_at, beat_at FROM worker_heartbeats ORDER BY worker_id"
        ).fetchall()


def test_last_beat_with_no_worker_ever_is_none(db, clock):
    assert PostgresWorkerLiveness(db, clock).last_beat() is None


def test_first_beat_inserts_row_with_start_and_beat_at_clock_time(db, clock):
    PostgresWorkerLiveness(db, clock).beat("w1")
    assert _rows(db) == [("w1", T0, T0)]


def test_second_beat_moves_beat_at_and_keeps_started_at(db, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    liveness.beat("w1")
    clock.advance(timedelta(seconds=5))
    liveness.beat("w1")
    assert _rows(db) == [("w1", T0, T0 + timedelta(seconds=5))]


def test_last_beat_is_newest_of_all_workers(db, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    liveness.beat("w1")
    clock.advance(timedelta(seconds=7))
    liveness.beat("w2")
    clock.advance(timedelta(seconds=1))
    assert liveness.last_beat() == T0 + timedelta(seconds=7)


def test_forget_removes_only_that_worker(db, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    liveness.beat("w1")
    liveness.beat("w2")
    liveness.forget("w1")
    assert [row[0] for row in _rows(db)] == ["w2"]
