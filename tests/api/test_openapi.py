from pathlib import Path

from screener.api.main import render_openapi
from screener.api.settings import Settings

COMMITTED = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
HINT = "docs/openapi.json is out of date. Run: uv run screener-api export-openapi"


def test_committed_openapi_matches_generated_document():
    generated = render_openapi(Settings())
    assert COMMITTED.read_text(encoding="utf-8") == generated, HINT


def test_openapi_has_stable_format():
    text = render_openapi(Settings())
    assert text.endswith("}\n")
    assert not text.endswith("\n\n")
    assert text == render_openapi(Settings())


def test_openapi_describes_health_routes_and_problem_schema():
    import json

    document = json.loads(render_openapi(Settings()))
    assert "/api/v1/health/live" in document["paths"]
    ready = document["paths"]["/api/v1/health/ready"]["get"]
    assert {"200", "500", "503"} <= set(ready["responses"])
    problem = ready["responses"]["500"]["content"]["application/problem+json"]
    assert problem["schema"] == {"$ref": "#/components/schemas/ProblemDetail"}
    assert {"code", "request_id", "status", "title", "type"} <= set(
        document["components"]["schemas"]["ProblemDetail"]["required"]
    )


def test_openapi_has_exactly_the_v1_routes():
    import json

    document = json.loads(render_openapi(Settings()))
    routes = {
        (method.upper(), path)
        for path, operations in document["paths"].items()
        for method in operations
    }
    assert routes == {
        ("GET", "/api/v1/health/live"),
        ("GET", "/api/v1/health/ready"),
        ("POST", "/api/v1/screener-runs"),
        ("GET", "/api/v1/screener-runs"),
        ("GET", "/api/v1/screener-runs/{run_id}"),
        ("GET", "/api/v1/screener-runs/{run_id}/candidates"),
        ("GET", "/api/v1/screener-runs/{run_id}/candidates/{candidate_id}"),
        ("POST", "/api/v1/backtest-runs"),
        ("GET", "/api/v1/backtest-runs"),
        ("GET", "/api/v1/backtest-runs/{run_id}"),
        ("GET", "/api/v1/backtest-runs/{run_id}/trades"),
        ("GET", "/api/v1/backtest-runs/{run_id}/trades/{trade_id}"),
        ("GET", "/api/v1/jobs/{job_id}"),
        ("POST", "/api/v1/jobs/{job_id}/cancel"),
    }


def test_openapi_problem_responses_use_problem_media_type():
    import json

    document = json.loads(render_openapi(Settings()))
    operation = document["paths"]["/api/v1/screener-runs"]["post"]
    responses = operation["responses"]
    assert {"202", "409", "422", "503"} <= set(responses)
    assert "application/problem+json" in responses["409"]["content"]
    params = {p["name"] for p in operation["parameters"]}
    assert "Idempotency-Key" in params
