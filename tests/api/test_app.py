from fastapi.testclient import TestClient

from screener.api.app import create_app
from screener.api.health import State
from screener.api.settings import Settings
from tests.api.conftest import build_test_app


class _Fixed:
    name = "database"

    def check(self):
        return State.UNAVAILABLE


def test_create_app_twice_gives_independent_apps():
    a = create_app(Settings(cors_origins=("http://a.test",)))
    b = create_app(Settings(cors_origins=("http://b.test",)), probes=[_Fixed()])
    assert a is not b
    assert a.state.settings.cors_origins == ("http://a.test",)
    assert b.state.settings.cors_origins == ("http://b.test",)
    assert TestClient(a).get("/api/v1/health/ready").status_code == 200
    assert TestClient(b).get("/api/v1/health/ready").status_code == 503


def test_test_routes_do_not_leak_into_production_app():
    build_test_app()
    response = TestClient(create_app(Settings())).post("/test/items", json={})
    assert response.status_code == 404
