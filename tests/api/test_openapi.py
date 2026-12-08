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
