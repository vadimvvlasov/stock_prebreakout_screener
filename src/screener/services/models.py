"""Frozen value objects returned and accepted by the services."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from screener.domain.enums import AdjustmentMode, PitLabel

__all__ = ["AdjustmentMode", "PitLabel"]  # re-exported for the API mapping table


class RunType(StrEnum):
    SCREENER = "screener"
    BACKTEST = "backtest"


class DataKind(StrEnum):
    REAL = "real"
    SYNTHETIC = "synthetic"


class SnapshotStatus(StrEnum):
    OK = "ok"
    INVALID = "invalid"


class JobStatus(StrEnum):
    """ADR-033 job statuses; ``done`` does not exist."""

    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    CANCEL_REQUESTED = "cancel_requested"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED})


@dataclass(frozen=True)
class DataQualitySummary:
    """Counts from the snapshot manifest's ``coverage`` and ``failed_symbols``."""

    symbols: int
    failed_symbols: int
    expected_sessions: int
    present_sessions: int


@dataclass(frozen=True)
class SnapshotInfo:
    """One snapshot directory. ``None`` means unknown, never a default."""

    snapshot_id: str
    status: SnapshotStatus
    data_kind: DataKind | None
    pit_labels: tuple[PitLabel, ...] | None
    snapshot_hash: str | None = None
    provider_id: str | None = None
    provider_version: str | None = None
    universe_snapshot_id: str | None = None
    adjustment_mode: AdjustmentMode | None = None
    data_through: date | None = None
    pit_limitations: tuple[str, ...] | None = None
    data_quality: DataQualitySummary | None = None


@dataclass(frozen=True)
class ScreenerRunRequest:
    snapshot_id: str
    rule_set_version_id: str
    as_of_date: date
    run_type: RunType = RunType.SCREENER


@dataclass(frozen=True)
class BacktestRunRequest:
    snapshot_id: str
    rule_set_version_id: str
    execution_model_version_id: str
    start_date: date
    end_date: date
    run_type: RunType = RunType.BACKTEST


RunRequest = ScreenerRunRequest | BacktestRunRequest


@dataclass(frozen=True)
class RunReceipt:
    """What creation returns. On an idempotent replay ``status`` is the job's
    current status; every other field is the original one."""

    run_id: str
    run_type: RunType
    job_id: str
    status: JobStatus
    created_at: datetime


@dataclass(frozen=True)
class IdempotencyKey:
    owner: str
    key: str


@dataclass(frozen=True)
class PitInfo:
    """Domain labels as given; ``None`` means the snapshot did not say."""

    labels: tuple[PitLabel, ...] | None
    limitations: tuple[str, ...] | None


@dataclass(frozen=True)
class Provenance:
    """Fixed when the run is created and stored with it (spec 11.1)."""

    snapshot_id: str
    snapshot_hash: str | None
    provider_id: str | None
    provider_version: str | None
    universe_snapshot_id: str | None
    rule_set_version_id: str
    rule_version: str | None
    execution_model_version_id: str | None
    algorithm_commit: str | None
    as_of_date: date | None
    start_date: date | None
    end_date: date | None
    data_through: date | None
    adjustment_mode: AdjustmentMode | None
    data_kind: DataKind | None
    pit: PitInfo
    data_quality: DataQualitySummary | None


@dataclass(frozen=True)
class RunSubmission:
    """Everything the submitter stores atomically: run, job and key record."""

    request: RunRequest
    request_hash: str
    provenance: Provenance
    idempotency: IdempotencyKey | None


@dataclass(frozen=True)
class ResultRef:
    """Points at a stored result. ``synthetic`` is always stated, never implied."""

    run_id: str
    synthetic: bool
