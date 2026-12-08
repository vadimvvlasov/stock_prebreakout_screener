import pytest
from fastapi.testclient import TestClient

from screener.api.health import State, worst
from tests.api.conftest import build_test_app


class FakeProbe:
    def __init__(self, name, state):
        self.name = name
        self._state = state

    def check(self):
        if isinstance(self._state, Exception):
            raise self._state
        return self._state


def _ready(probes):
    client = TestClient(build_test_app(probes=probes), raise_server_exceptions=False)
    return client.get("/api/v1/health/ready")


def test_live_returns_ok(client):
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_by_default_is_unknown_with_200(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "unknown",
        "components": {"database": "unknown", "worker": "unknown"},
    }


@pytest.mark.parametrize(
    ("db", "worker", "overall", "http"),
    [
        (State.READY, State.READY, "ready", 200),
        (State.READY, State.UNKNOWN, "unknown", 200),
        (State.UNKNOWN, State.DEGRADED, "degraded", 200),
        (State.DEGRADED, State.UNAVAILABLE, "unavailable", 503),
        (State.UNAVAILABLE, State.READY, "unavailable", 503),
    ],
)
def test_ready_overall_is_worst_component(db, worker, overall, http):
    response = _ready([FakeProbe("database", db), FakeProbe("worker", worker)])
    assert response.status_code == http
    body = response.json()
    assert body["status"] == overall
    assert body["components"] == {"database": db.value, "worker": worker.value}


def test_ready_raising_probe_is_unavailable_without_exception_text():
    error = RuntimeError("postgres://user:pw@db.internal:5432/x /srv/app.py Traceback")
    response = _ready([FakeProbe("database", error), FakeProbe("worker", State.READY)])
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "components": {"database": "unavailable", "worker": "ready"},
    }
    for leaked in ("postgres", "db.internal", "/srv", "Traceback", "RuntimeError"):
        assert leaked not in response.text


def test_worst_of_nothing_is_ready():
    assert worst([]) is State.READY
