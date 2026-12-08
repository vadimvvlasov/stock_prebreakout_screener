"""Ports: the only way services reach storage and the queue.

A storage adapter turns a lost database connection into
``JobQueueUnavailableError``; services never see a driver exception.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from screener.services.models import (
    IdempotencyKey,
    JobStatus,
    RunReceipt,
    RunSubmission,
    RunType,
    SnapshotInfo,
)
from screener.services.queries import (
    CandidateQuery,
    RunListQuery,
    SortValue,
    TradeQuery,
)
from screener.services.results import (
    BacktestSummary,
    Candidate,
    RunRecord,
    ScreenerSummary,
    StoredTrade,
)


class SnapshotCatalog(Protocol):
    def list(self) -> Sequence[SnapshotInfo]: ...

    def get(self, snapshot_id: str) -> SnapshotInfo | None: ...


@dataclass(frozen=True)
class IdempotencyRecord:
    """A live (not expired) key record and the receipt it stands for."""

    run_type: RunType
    request_hash: str
    receipt: RunReceipt


class RunSubmitter(Protocol):
    def find_idempotent(self, key: IdempotencyKey) -> IdempotencyRecord | None:
        """The live record for ``key``; an expired one is ``None``."""
        ...

    def submit(self, submission: RunSubmission) -> RunReceipt:
        """Insert job, run and key record in one transaction.

        With a key, a live record found under the same lock is replayed (same
        type and hash) or raises ``IdempotencyConflictError``.
        """
        ...


@dataclass(frozen=True)
class RunPosition:
    """Keyset position in a run list (``created_at`` desc, ``run_id`` asc)."""

    created_at: datetime
    run_id: str


@dataclass(frozen=True)
class RowPosition:
    """Keyset position in a candidate or trade list: sort value, then row id."""

    value: SortValue
    row_id: str


class RunStore(Protocol):
    def get_run(self, run_type: RunType, run_id: str) -> RunRecord | None:
        """``summary`` is filled only when the job ``succeeded``."""
        ...

    def list_runs(
        self,
        run_type: RunType,
        query: RunListQuery,
        after: RunPosition | None,
        limit: int,
    ) -> Sequence[RunRecord]: ...

    def list_candidates(
        self,
        run_id: str,
        query: CandidateQuery,
        after: RowPosition | None,
        limit: int,
    ) -> Sequence[Candidate]: ...

    def get_candidate(self, run_id: str, candidate_id: str) -> Candidate | None: ...

    def list_trades(
        self,
        run_id: str,
        query: TradeQuery,
        after: RowPosition | None,
        limit: int,
    ) -> Sequence[StoredTrade]: ...

    def get_trade(self, run_id: str, trade_id: str) -> StoredTrade | None: ...


@dataclass(frozen=True)
class RunOfJob:
    run_id: str
    run_type: RunType


class ResultStore(Protocol):
    """Publishing side. Each ``replace_*`` call is one transaction that replaces
    any earlier result of the run, so a retried job publishes exactly once."""

    def run_for_job(self, job_id: str) -> RunOfJob | None: ...

    def replace_screener_result(
        self,
        run_id: str,
        summary: ScreenerSummary,
        candidates: Sequence[tuple[Candidate, str | None]],
    ) -> None:
        """``candidates`` pairs each candidate with its sector facet key."""
        ...

    def replace_backtest_result(
        self, run_id: str, summary: BacktestSummary, trades: Sequence[StoredTrade]
    ) -> None: ...


@dataclass(frozen=True)
class JobView:
    """The public part of a job row. No worker id, params or messages."""

    id: str
    type: RunType
    status: JobStatus
    params_hash: str
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    finished_at: datetime | None
    current_stage: str | None
    progress_completed: int | None
    progress_total: int | None
    progress_unit: str | None
    heartbeat_at: datetime | None
    attempt: int
    max_attempts: int
    result_run_id: str | None
    error_code: str | None
    cancellation_requested_at: datetime | None


@dataclass(frozen=True)
class CancelResult:
    job: JobView
    already_terminal: bool


class JobStore(Protocol):
    def get(self, job_id: str) -> JobView | None: ...

    def request_cancel(self, job_id: str) -> CancelResult | None:
        """``None`` for an unknown id."""
        ...
