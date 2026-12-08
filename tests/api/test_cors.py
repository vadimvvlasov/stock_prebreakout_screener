from fastapi.testclient import TestClient

from screener.api.settings import Settings
from tests.api.conftest import build_test_app

URL = "/api/v1/health/live"


def _client(origins):
    return TestClient(build_test_app(Settings(cors_origins=origins)))


def test_allowed_origin_is_echoed():
    response = _client(("http://ui.test",)).get(URL, headers={"Origin": "http://ui.test"})
    assert response.headers["access-control-allow-origin"] == "http://ui.test"


def test_unlisted_origin_gets_no_cors_headers():
    response = _client(("http://ui.test",)).get(URL, headers={"Origin": "http://evil.test"})
    assert "access-control-allow-origin" not in response.headers


def test_no_configured_origins_allows_none_never_wildcard():
    response = _client(()).get(URL, headers={"Origin": "http://ui.test"})
    assert "access-control-allow-origin" not in response.headers


def test_preflight_for_allowed_origin_succeeds_with_request_id():
    response = _client(("http://ui.test",)).options(
        URL, headers={"Origin": "http://ui.test", "Access-Control-Request-Method": "GET"}
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://ui.test"
    assert response.headers["X-Request-ID"]
