"""The services the HTTP API calls, and the bundle used when no database is wired."""

from collections.abc import Sequence
from dataclasses import dataclass

from screener.services.errors import JobQueueUnavailableError
from screener.services.handlers import HandlerRegistry
from screener.services.jobs import JobService
from screener.services.models import SnapshotInfo
from screener.services.provenance import BuildInfo, ProvenanceBuilder
from screener.services.registries import ExecutionModelRegistry, RuleSetRegistry
from screener.services.runs import RunCreationService, RunQueryService


@dataclass(frozen=True)
class ApiServices:
    creation: RunCreationService
    queries: RunQueryService
    jobs: JobService


class _EmptyCatalog:
    def list(self) -> Sequence[SnapshotInfo]:
        return []

    def get(self, snapshot_id: str) -> SnapshotInfo | None:
        return None


class UnavailableStore:
    """Stands in for every storage port when no database is configured: each
    call fails as ``JobQueueUnavailableError`` (503), never as empty success."""

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)

        def unavailable(*args: object, **kwargs: object):
            raise JobQueueUnavailableError

        return unavailable


def unwired_services(build: BuildInfo | None = None) -> ApiServices:
    """Empty registries and no handlers (production until #254/#157): creation
    answers ``RUN_HANDLER_NOT_AVAILABLE`` before any storage is touched."""
    store = UnavailableStore()
    creation = RunCreationService(
        _EmptyCatalog(),
        RuleSetRegistry(),
        ExecutionModelRegistry(),
        HandlerRegistry(),
        store,  # type: ignore[arg-type]
        ProvenanceBuilder(build or BuildInfo()),
    )
    return ApiServices(creation, RunQueryService(store), JobService(store))  # type: ignore[arg-type]
