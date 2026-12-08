"""App factory. No module-level app: each call builds an independent app."""

from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import screener
from screener.api.errors import ProblemDetail, install_error_handlers
from screener.api.health import HealthProbe, build_health_router, default_probes
from screener.api.paths import API_PREFIX
from screener.api.request_context import RequestContextMiddleware
from screener.api.routes.jobs import build_jobs_router
from screener.api.routes.runs import (
    build_backtest_runs_router,
    build_screener_runs_router,
)
from screener.api.settings import Settings
from screener.services.bundle import ApiServices, unwired_services
from screener.services.provenance import BuildInfo

_PROBLEM_REF = {"$ref": "#/components/schemas/ProblemDetail"}


def create_app(
    settings: Settings,
    probes: Sequence[HealthProbe] | None = None,
    services: ApiServices | None = None,
) -> FastAPI:
    """``services`` is wired by the composition root (``screener.server``); without
    it the run and job routes exist but answer 503 (no handlers, no database)."""
    app = FastAPI(
        title="Stock Pre-Breakout Screener API",
        version=screener.__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.services = services or unwired_services(BuildInfo(settings.algorithm_commit))
    install_error_handlers(app)
    for router in (
        build_health_router(default_probes() if probes is None else probes),
        build_screener_runs_router(),
        build_backtest_runs_router(),
        build_jobs_router(),
    ):
        app.include_router(router, prefix=API_PREFIX, responses={500: {"model": ProblemDetail}})
    # Added last = outermost: request id covers CORS responses too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Request-ID", "Idempotency-Key"],
        expose_headers=["Location", "X-Request-ID"],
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
