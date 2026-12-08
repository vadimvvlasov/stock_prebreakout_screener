"""Test doubles for the service ports and fake (synthetic) run handlers."""

from collections.abc import Sequence

from screener.services.handlers import HandlerRegistry, Progress, raise_if_cancelled
from screener.services.models import (
    BacktestResult,
    ResultRef,
    RunReceipt,
    RunRequest,
    RunType,
    ScreenerRunResult,
    SnapshotInfo,
)


class FakeSnapshotCatalog:
    def __init__(self, snapshots: Sequence[SnapshotInfo] = ()) -> None:
        self._by_id = {s.snapshot_id: s for s in snapshots}

    def list(self) -> Sequence[SnapshotInfo]:
        return list(self._by_id.values())

    def get(self, snapshot_id: str) -> SnapshotInfo | None:
        return self._by_id.get(snapshot_id)


class FakeRunStore:
    def __init__(
        self,
        screener: Sequence[ScreenerRunResult] = (),
        backtests: Sequence[BacktestResult] = (),
    ) -> None:
        self._screener = {r.run_id: r for r in screener}
        self._backtests = {r.run_id: r for r in backtests}

    def get_screener_run(self, run_id: str) -> ScreenerRunResult | None:
        return self._screener.get(run_id)

    def get_backtest(self, run_id: str) -> BacktestResult | None:
        return self._backtests.get(run_id)


class RecordingSubmitter:
    def __init__(self) -> None:
        self.submitted: list[RunRequest] = []

    def submit(self, request: RunRequest) -> RunReceipt:
        self.submitted.append(request)
        return RunReceipt(f"run-{len(self.submitted)}", request.run_type)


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

    def execute(self, params: RunRequest, ctx) -> ResultRef:
        for done in range(1, self._steps + 1):
            raise_if_cancelled(ctx)
            ctx.heartbeat()
            ctx.report_progress(done, self._steps, "step")
        return ResultRef(run_id="fake", synthetic=True)


class SyntheticAllowedRegistry(HandlerRegistry):
    """Test-only registry that accepts synthetic handlers."""

    def _admit(self, handler) -> None:
        return None


def registry_with_fakes(*run_types: RunType) -> SyntheticAllowedRegistry:
    registry = SyntheticAllowedRegistry()
    for run_type in run_types:
        registry.register(run_type, FakeHandler())
    return registry
