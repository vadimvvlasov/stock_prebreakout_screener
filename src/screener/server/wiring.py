"""Build the API services over PostgreSQL."""

from datetime import timedelta

from screener.db.connection import ConnectionSource
from screener.jobs.clock import Clock, SystemClock
from screener.jobs.policy import DEFAULT_MAX_ATTEMPTS
from screener.jobs.postgres_queue import PostgresJobQueue
from screener.services.bundle import ApiServices
from screener.services.handlers import HandlerRegistry
from screener.services.jobs import JobService
from screener.services.ports import SnapshotCatalog
from screener.services.provenance import BuildInfo, ProvenanceBuilder
from screener.services.registries import ExecutionModelRegistry, RuleSetRegistry
from screener.services.runs import RunCreationService, RunQueryService
from screener.storage.jobs import PostgresJobStore
from screener.storage.runs import PostgresRunStore
from screener.storage.submitter import (
    DEFAULT_IDEMPOTENCY_TTL,
    JobInserter,
    PostgresRunSubmitter,
)


def build_services(
    source: ConnectionSource,
    *,
    catalog: SnapshotCatalog,
    rule_sets: RuleSetRegistry,
    execution_models: ExecutionModelRegistry,
    handlers: HandlerRegistry,
    build: BuildInfo,
    clock: Clock | None = None,
    idempotency_ttl: timedelta = DEFAULT_IDEMPOTENCY_TTL,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    insert_job: JobInserter | None = None,
) -> ApiServices:
    clock = clock or SystemClock()
    queue = PostgresJobQueue(source, clock)
    submitter = PostgresRunSubmitter(
        source,
        queue,
        clock,
        idempotency_ttl=idempotency_ttl,
        max_attempts=max_attempts,
        insert_job=insert_job,
    )
    creation = RunCreationService(
        catalog, rule_sets, execution_models, handlers, submitter, ProvenanceBuilder(build)
    )
    return ApiServices(
        creation=creation,
        queries=RunQueryService(PostgresRunStore(source, clock)),
        jobs=JobService(PostgresJobStore(queue)),
    )
