"""Test doubles for the service ports and fake (synthetic) run handlers."""

from collections.abc import Sequence
from datetime import UTC, datetime

from screener.services.handlers import HandlerRegistry, Progress, raise_if_cancelled
from screener.services.models import (
    IdempotencyKey,
    JobStatus,
    ResultRef,
    RunReceipt,
    RunRequest,
    RunSubmission,
    RunType,
    SnapshotInfo,
)
from screener.services.ports import IdempotencyRecord
from screener.services.registries import (
    ExecutionModelRegistry,
    ExecutionModelVersion,
    RuleSetRegistry,
    RuleSetVersion,
)

CREATED_AT = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
SYNTHETIC_RULES = "synthetic-rules-1"
SYNTHETIC_MODEL = "synthetic-exec-1"


class FakeSnapshotCatalog:
    def __init__(self, snapshots: Sequence[SnapshotInfo] = ()) -> None:
        self._by_id = {s.snapshot_id: s for s in snapshots}

    def list(self) -> Sequence[SnapshotInfo]:
        return list(self._by_id.values())

    def get(self, snapshot_id: str) -> SnapshotInfo | None:
        return self._by_id.get(snapshot_id)


class RecordingSubmitter:
    """Keeps submissions in memory; ``records`` holds idempotency records."""

    def __init__(self) -> None:
        self.submissions: list[RunSubmission] = []
        self.records: dict[IdempotencyKey, IdempotencyRecord] = {}

    @property
    def submitted(self) -> list[RunRequest]:
        return [s.request for s in self.submissions]

    def find_idempotent(self, key: IdempotencyKey) -> IdempotencyRecord | None:
        return self.records.get(key)

    def submit(self, submission: RunSubmission) -> RunReceipt:
        self.submissions.append(submission)
        n = len(self.submissions)
        receipt = RunReceipt(
            f"run-{n}", submission.request.run_type, f"job-{n}", JobStatus.QUEUED, CREATED_AT
        )
        if submission.idempotency is not None:
            self.records[submission.idempotency] = IdempotencyRecord(
                submission.request.run_type, submission.request_hash, receipt
            )
        return receipt


class FakeRunContext:
    """Records calls; validates progress like a real context must."""

    def __init__(
        self,
        cancel_after_heartbeats: int | None = None,
        job_id: str = "fake-job",
        attempt: int = 1,
    ) -> None:
        self.job_id = job_id
        self.attempt = attempt
        self.progress: list[Progress] = []
        self.heartbeats = 0
        self.cancel_requested = False
        self._cancel_after = cancel_after_heartbeats

    def report_progress(self, completed: int, total: int | None, unit: str) -> None:
        self.progress.append(Progress(completed, total, unit))

    def heartbeat(self) -> None:
        self.heartbeats += 1
        if self._cancel_after is not None and self.heartbeats >= self._cancel_after:
            self.cancel_requested = True

    def is_cancel_requested(self) -> bool:
        return self.cancel_requested


class FakeHandler:
    """Runs ``steps`` steps, reporting progress and checking for cancel."""

    synthetic = True

    def __init__(self, steps: int = 3) -> None:
        self._steps = steps
        self.calls = 0

    def execute(self, params: RunRequest, ctx) -> ResultRef:
        self.calls += 1
        for done in range(1, self._steps + 1):
            raise_if_cancelled(ctx)
            ctx.heartbeat()
            ctx.report_progress(done, self._steps, "step")
        return ResultRef(run_id="fake", synthetic=True)


class SyntheticAllowedRegistry(HandlerRegistry):
    """Test-only registry that accepts synthetic handlers."""

    def _admit(self, handler) -> None:
        return None


class SyntheticRuleSets(RuleSetRegistry):
    """Test-only: accepts synthetic rule sets."""

    def _admit(self, entry) -> None:
        return None


class SyntheticExecutionModels(ExecutionModelRegistry):
    """Test-only: accepts synthetic execution models."""

    def _admit(self, entry) -> None:
        return None


def registry_with_fakes(*run_types: RunType) -> SyntheticAllowedRegistry:
    registry = SyntheticAllowedRegistry()
    for run_type in run_types:
        registry.register(run_type, FakeHandler())
    return registry


def synthetic_rule_sets(*ids: str) -> SyntheticRuleSets:
    registry = SyntheticRuleSets()
    for version_id in ids or (SYNTHETIC_RULES,):
        registry.register(version_id, RuleSetVersion(version_id, synthetic=True))
    return registry


def synthetic_execution_models(*ids: str) -> SyntheticExecutionModels:
    registry = SyntheticExecutionModels()
    for version_id in ids or (SYNTHETIC_MODEL,):
        registry.register(version_id, ExecutionModelVersion(version_id, synthetic=True))
    return registry
