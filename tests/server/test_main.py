import pytest
from fastapi.testclient import TestClient

from screener.api.app import create_app
from screener.api.settings import Settings
from screener.server import main
from screener.services.errors import SyntheticHandlerError
from screener.services.handlers import build_production_handler_registry
from screener.services.models import RunType
from tests.support.runs import SCREENER_BODY
from tests.support.services import FakeHandler


def test_without_database_url_no_services_are_wired():
    assert main.production_services(Settings()) is None


def test_production_registry_refuses_the_test_handler():
    with pytest.raises(SyntheticHandlerError):
        build_production_handler_registry({RunType.SCREENER: FakeHandler()})


def test_production_wiring_with_database_creates_no_job(db, monkeypatch, blank_db_url):
    services = main.production_services(Settings(database_url=blank_db_url))
    client = TestClient(create_app(Settings(), services=services), raise_server_exceptions=False)
    response = client.post("/api/v1/screener-runs", json=SCREENER_BODY)
    assert (response.status_code, response.json()["code"]) == (503, "RUN_HANDLER_NOT_AVAILABLE")
    with db() as conn:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    assert client.get("/api/v1/screener-runs").json()["items"] == []


def test_console_script_passes_production_wiring(monkeypatch):
    calls = {}
    monkeypatch.setattr(main.api_main.uvicorn, "run", lambda app, **kw: calls.update(app=app))
    monkeypatch.delenv("SCREENER_DATABASE_URL", raising=False)
    assert main.main([]) == 0
    assert calls["app"].state.services is not None


def test_console_script_passes_production_probes(monkeypatch):
    calls = {}
    monkeypatch.setattr(main.api_main.uvicorn, "run", lambda app, **kw: calls.update(app=app))
    monkeypatch.setenv("SCREENER_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x")
    monkeypatch.setattr(main, "production_services", lambda settings: None)
    assert main.main([]) == 0
    response = TestClient(calls["app"]).get("/api/v1/health/ready")
    assert response.json()["components"]["database"] == "unavailable"
