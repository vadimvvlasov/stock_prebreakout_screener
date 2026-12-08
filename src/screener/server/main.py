"""Console script ``screener-api``: the API with its production wiring.

Production registers no handler, rule set or execution model (#254, #157), so
creation answers 503 ``RUN_HANDLER_NOT_AVAILABLE`` and no job is created.
With ``SCREENER_DATABASE_URL`` set, job and run reads use PostgreSQL and
``/health/ready`` probes the database and worker liveness (ADR-037).
"""

from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from psycopg_pool import ConnectionPool

from screener.api import main as api_main
from screener.api.settings import Settings
from screener.server.probes import production_probes
from screener.server.wiring import build_services
from screener.services.bundle import ApiServices
from screener.services.handlers import build_production_handler_registry
from screener.services.provenance import BuildInfo
from screener.services.registries import ExecutionModelRegistry, RuleSetRegistry
from screener.services.snapshots import FilesystemSnapshotCatalog


def production_services(settings: Settings) -> ApiServices | None:
    if settings.database_url is None:
        return None
    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=4,
        kwargs={"options": "-c timezone=UTC"},
        open=True,
    )
    return build_services(
        pool.connection,
        catalog=FilesystemSnapshotCatalog(Path(settings.snapshots_dir)),
        rule_sets=RuleSetRegistry(),
        execution_models=ExecutionModelRegistry(),
        handlers=build_production_handler_registry(),
        build=BuildInfo(settings.algorithm_commit),
        idempotency_ttl=timedelta(seconds=settings.idempotency_ttl_seconds),
    )


def main(argv: Sequence[str] | None = None) -> int:
    return api_main.main(
        argv, services_factory=production_services, probes_factory=production_probes
    )


if __name__ == "__main__":
    raise SystemExit(main())
