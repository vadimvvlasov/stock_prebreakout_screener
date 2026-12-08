"""Request validation and CORS of the run routes (no database needed)."""

import pytest
from fastapi.testclient import TestClient

from screener.api.app import create_app
from screener.api.settings import Settings
from tests.support.runs import BACKTEST_BODY, SCREENER_BODY

SECRET = "SUBMITTED-SECRET-VALUE"
SCREENER, BACKTEST = "/api/v1/screener-runs", "/api/v1/backtest-runs"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings()), raise_server_exceptions=False)


def _validation(response) -> list[dict]:
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert SECRET not in response.text
    return response.json()["errors"]


@pytest.mark.parametrize(
    ("path", "body", "location", "error"),
    [
        (SCREENER, SCREENER_BODY | {"threshold": SECRET}, "body.threshold", "extra_forbidden"),
        (SCREENER, SCREENER_BODY | {"snapshot_id": 12345}, "body.snapshot_id", "string_type"),
        (SCREENER, SCREENER_BODY | {"as_of_date": SECRET}, "body.as_of_date", "date_from_datetime_parsing"),
        (SCREENER, SCREENER_BODY | {"as_of_date": 1767312000}, "body.as_of_date", "value_error"),
        (SCREENER, {k: v for k, v in SCREENER_BODY.items() if k != "rule_set_version_id"},
         "body.rule_set_version_id", "missing"),
        (BACKTEST, BACKTEST_BODY | {"slippage": 0.01}, "body.slippage", "extra_forbidden"),
        (BACKTEST, {k: v for k, v in BACKTEST_BODY.items() if k != "end_date"},
         "body.end_date", "missing"),
        (BACKTEST, BACKTEST_BODY | {"start_date": "2026-02-01", "end_date": "2026-01-01"},
         "body", "value_error"),
    ],
)
def test_invalid_body_is_422_with_safe_errors(client, path, body, location, error):
    errors = _validation(client.post(path, json=body))
    assert [(e["location"], e["code"]) for e in errors] == [(location, error)]


@pytest.mark.parametrize("path", [SCREENER, BACKTEST])
def test_malformed_json_is_400(client, path):
    response = client.post(
        path, content=b'{"snapshot_id": "' + SECRET.encode(), headers={"Content-Type": "application/json"}
    )
    assert (response.status_code, response.json()["code"]) == (400, "BAD_REQUEST")
    assert SECRET not in response.text


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/screener-runs/x/candidates?unknown=1",
        "/api/v1/screener-runs/x/candidates?state=rejected",
        "/api/v1/screener-runs/x/candidates?limit=0",
        "/api/v1/screener-runs/x/candidates?limit=101",
        "/api/v1/screener-runs/x/candidates?limit=ten",
        "/api/v1/screener-runs/x/candidates?limit=1.5",
        "/api/v1/screener-runs/x/candidates?sort_by=name",
        "/api/v1/screener-runs/x/candidates?sort_order=up",
        "/api/v1/screener-runs/x/candidates?min_score=nan",
        "/api/v1/screener-runs?status=done",
        "/api/v1/backtest-runs?status=done",
        "/api/v1/screener-runs?offset=10",
        "/api/v1/backtest-runs/x/trades?sort_by=net_pnl",
        "/api/v1/backtest-runs/x/trades?unknown=1",
    ],
)
def test_invalid_query_is_422_before_any_storage_access(client, url):
    _validation(client.get(url))


def test_production_app_creates_no_job_for_valid_requests(client):
    """Empty registries, no handlers: 503 before snapshot, rules or database."""
    for path, body in ((SCREENER, SCREENER_BODY), (BACKTEST, BACKTEST_BODY)):
        response = client.post(path, json=body, headers={"Idempotency-Key": "k"})
        assert (response.status_code, response.json()["code"]) == (503, "RUN_HANDLER_NOT_AVAILABLE")


@pytest.mark.parametrize(
    "url", ["/api/v1/jobs/x", "/api/v1/screener-runs", "/api/v1/backtest-runs/x"]
)
def test_production_app_without_database_reads_are_503(client, url):
    response = client.get(url)
    assert (response.status_code, response.json()["code"]) == (503, "JOB_QUEUE_UNAVAILABLE")


def test_preflight_for_post_with_idempotency_key_succeeds():
    client = TestClient(create_app(Settings(cors_origins=("http://ui.test",))))
    response = client.options(
        SCREENER,
        headers={
            "Origin": "http://ui.test",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, idempotency-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://ui.test"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()


def test_cors_exposes_location_header():
    client = TestClient(create_app(Settings(cors_origins=("http://ui.test",))))
    response = client.post(SCREENER, json=SCREENER_BODY, headers={"Origin": "http://ui.test"})
    assert "location" in response.headers["access-control-expose-headers"].lower()
