import logging
import socket
import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from screener.api.app import create_app
from screener.api.health import State
from screener.api.settings import Settings
from screener.server.probes import BoundedProbe, production_probes, worker_state
from screener.worker.liveness import PostgresWorkerLiveness
from tests.support.jobs import T0, TICK

STALE = timedelta(seconds=30)
# Nothing listens on port 1; the password and user must never be echoed.
DOWN_URL = "postgresql://probeuser:s3cret-pw@127.0.0.1:1/screener"


def _ready(settings: Settings, clock=None):
    app = create_app(Settings(), probes=production_probes(settings, clock))
    return TestClient(app, raise_server_exceptions=False).get("/api/v1/health/ready")


# --- worker_state: pure threshold rule ---------------------------------------


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(0), State.READY),
        (STALE - TICK, State.READY),
        (STALE, State.READY),  # exactly at the threshold is not stale
        (STALE + TICK, State.DEGRADED),
    ],
)
def test_worker_state_threshold_boundaries(age, expected):
    assert worker_state(T0 - age, T0, STALE) is expected


def test_worker_state_without_any_beat_is_degraded():
    assert worker_state(None, T0, STALE) is State.DEGRADED


# --- no database configured ---------------------------------------------------


def test_without_database_url_both_components_unknown():
    response = _ready(Settings())
    assert response.status_code == 200
    assert response.json() == {
        "status": "unknown",
        "components": {"database": "unknown", "worker": "unknown"},
    }


# --- real PostgreSQL ----------------------------------------------------------


def test_worker_running_reports_ready(db, blank_db_url, clock):
    PostgresWorkerLiveness(db, clock).beat("w1")
    clock.advance(timedelta(seconds=2))
    response = _ready(Settings(database_url=blank_db_url), clock)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "components": {"database": "ready", "worker": "ready"},
    }


def test_worker_stale_past_threshold_is_degraded_with_200(db, blank_db_url, clock):
    PostgresWorkerLiveness(db, clock).beat("w1")
    # Default SCREENER_WORKER_STALE_AFTER_SECONDS is 30: one microsecond past it is stale.
    clock.advance(timedelta(seconds=30) + TICK)
    response = _ready(Settings(database_url=blank_db_url), clock)
    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "components": {"database": "ready", "worker": "degraded"},
    }


def test_worker_stale_threshold_follows_setting(db, blank_db_url, clock):
    PostgresWorkerLiveness(db, clock).beat("w1")
    clock.advance(timedelta(seconds=6))
    settings = Settings(database_url=blank_db_url, worker_stale_after_seconds=5)
    assert _ready(settings, clock).json()["components"]["worker"] == "degraded"


def test_worker_never_started_is_degraded_not_unknown(db, blank_db_url, clock):
    response = _ready(Settings(database_url=blank_db_url), clock)
    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "components": {"database": "ready", "worker": "degraded"},
    }


def test_worker_stopped_gracefully_is_degraded(db, blank_db_url, clock):
    liveness = PostgresWorkerLiveness(db, clock)
    liveness.beat("w1")
    liveness.forget("w1")
    assert _ready(Settings(database_url=blank_db_url), clock).json()["components"] == {
        "database": "ready",
        "worker": "degraded",
    }


# --- database down ------------------------------------------------------------


def test_database_down_is_unavailable_with_503(clock):
    response = _ready(Settings(database_url=DOWN_URL), clock)
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "components": {"database": "unavailable", "worker": "unknown"},
    }


def test_database_down_leaks_no_connection_detail_in_body_or_logs(clock, caplog):
    caplog.set_level(logging.DEBUG)
    response = _ready(Settings(database_url=DOWN_URL), clock)
    for leaked in ("probeuser", "s3cret", "127.0.0.1", "postgresql://", "refused", "/"):
        assert leaked not in response.text
    for leaked in ("probeuser", "s3cret", "127.0.0.1", "postgresql://", "refused"):
        assert leaked not in caplog.text
    assert "health probe database failed: OperationalError" in caplog.text


@pytest.fixture
def silent_server():
    """A TCP port that completes the handshake but never answers: an
    unresponsive database."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        yield f"postgresql://probeuser:s3cret-pw@127.0.0.1:{server.getsockname()[1]}/x"


def test_unresponsive_database_answers_unavailable_within_probe_timeout(silent_server, clock):
    settings = Settings(database_url=silent_server, health_probe_timeout_seconds=1)
    response = _ready(settings, clock)
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "components": {"database": "unavailable", "worker": "unavailable"},
    }


# --- BoundedProbe and /health/live --------------------------------------------


class _HangingProbe:
    name = "database"

    def __init__(self, release: threading.Event) -> None:
        self._release = release
        self.calls = 0

    def check(self) -> State:
        self.calls += 1
        self._release.wait(timeout=10)
        return State.READY


@pytest.fixture
def release():
    event = threading.Event()
    yield event
    event.set()


def test_bounded_probe_past_timeout_is_unavailable(release):
    probe = BoundedProbe(_HangingProbe(release), timedelta(milliseconds=50))
    app = create_app(Settings(), probes=[probe])
    response = TestClient(app).get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["components"] == {"database": "unavailable"}


def test_bounded_probe_passes_through_inner_state():
    class Degraded:
        name = "worker"

        def check(self):
            return State.DEGRADED

    assert BoundedProbe(Degraded(), timedelta(seconds=5)).check() is State.DEGRADED


def test_bounded_probe_reraises_inner_error():
    class Broken:
        name = "database"

        def check(self):
            raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        BoundedProbe(Broken(), timedelta(seconds=5)).check()


def test_live_does_not_run_probes(release):
    hanging = _HangingProbe(release)
    app = create_app(Settings(), probes=[BoundedProbe(hanging, timedelta(seconds=5))])
    response = TestClient(app).get("/api/v1/health/live")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})
    assert hanging.calls == 0
