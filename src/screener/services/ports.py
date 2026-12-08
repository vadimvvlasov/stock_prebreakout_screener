"""Ports: the only way services reach storage and the queue."""

from collections.abc import Sequence
from typing import Protocol

from screener.services.models import (
    BacktestResult,
    RunReceipt,
    RunRequest,
    ScreenerRunResult,
    SnapshotInfo,
)


class SnapshotCatalog(Protocol):
    def list(self) -> Sequence[SnapshotInfo]: ...

    def get(self, snapshot_id: str) -> SnapshotInfo | None: ...


class RunStore(Protocol):
    def get_screener_run(self, run_id: str) -> ScreenerRunResult | None: ...

    def get_backtest(self, run_id: str) -> BacktestResult | None: ...


class RunSubmitter(Protocol):
    def submit(self, request: RunRequest) -> RunReceipt: ...
