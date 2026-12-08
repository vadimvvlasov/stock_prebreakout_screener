"""App factory. No module-level app: each call builds an independent app."""

from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import screener
from screener.api.errors import ProblemDetail, install_error_handlers
from screener.api.health import HealthProbe, build_health_router, default_probes
from screener.api.request_context import RequestContextMiddleware
from screener.api.settings import Settings

API_PREFIX = "/api/v1"
_PROBLEM_REF = {"$ref": "#/components/schemas/ProblemDetail"}


def create_app(settings: Settings, probes: Sequence[HealthProbe] | None = None) -> FastAPI:
    app = FastAPI(
        title="Stock Pre-Breakout Screener API",
        version=screener.__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = settings
    install_error_handlers(app)
    app.include_router(
        build_health_router(default_probes() if probes is None else probes),
        prefix=API_PREFIX,
        responses={500: {"model": ProblemDetail}},
    )
    # Added last = outermost: request id covers CORS responses too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )
    app.add_middleware(RequestContextMiddleware)
    app.openapi = lambda: _openapi(app)  # type: ignore[method-assign]
    return app


def _openapi(app: FastAPI) -> dict:
    if app.openapi_schema is None:
        schema = FastAPI.openapi(app)
        _use_problem_media_type(schema)
        app.openapi_schema = schema
    return app.openapi_schema


def _use_problem_media_type(schema: dict) -> None:
    """Problem responses are application/problem+json, not application/json."""
    for path in schema.get("paths", {}).values():
        for operation in path.values():
            for response in operation.get("responses", {}).values():
                content = response.get("content", {})
                if content.get("application/json", {}).get("schema") == _PROBLEM_REF:
                    content["application/problem+json"] = content.pop("application/json")
