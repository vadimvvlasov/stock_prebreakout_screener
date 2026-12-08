"""Console script ``screener-api``: serve (default) or export-openapi."""

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import uvicorn

from screener.api.app import create_app
from screener.api.health import HealthProbe
from screener.api.settings import Settings, SettingsError
from screener.services.bundle import ApiServices

DEFAULT_OPENAPI_PATH = Path("docs/openapi.json")


def render_openapi(settings: Settings) -> str:
    """Stable key order, two-space indent, trailing newline."""
    document = create_app(settings).openapi()
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="screener-api")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="start the API (default)")
    export = sub.add_parser("export-openapi", help="write the OpenAPI document")
    export.add_argument("--output", type=Path, default=DEFAULT_OPENAPI_PATH)
    return parser


def main(
    argv: Sequence[str] | None = None,
    services_factory: Callable[[Settings], ApiServices | None] | None = None,
    probes_factory: Callable[[Settings], Sequence[HealthProbe]] | None = None,
) -> int:
    """``services_factory`` and ``probes_factory`` come from the composition root
    (``screener.server``); without them the app is served unwired (run and job
    routes answer 503, readiness components report ``unknown``)."""
    args = _parser().parse_args(argv)
    try:
        settings = Settings.from_env(os.environ)
    except SettingsError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if args.command == "export-openapi":
        args.output.write_text(render_openapi(settings), encoding="utf-8")
        return 0
    logging.basicConfig(level=settings.log_level, format="%(message)s")
    services = services_factory(settings) if services_factory else None
    probes = probes_factory(settings) if probes_factory else None
    uvicorn.run(
        create_app(settings, probes=probes, services=services),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
