"""Frozen value objects returned and accepted by the services."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from screener.domain.enums import PitLabel


class RunType(StrEnum):
    SCREENER = "screener"
    BACKTEST = "backtest"


class DataKind(StrEnum):
    REAL = "real"
    SYNTHETIC = "synthetic"


class SnapshotStatus(StrEnum):
    OK = "ok"
    INVALID = "invalid"


@dataclass(frozen=True)
class SnapshotInfo:
    """One snapshot directory. ``None`` means unknown, never a default."""

    snapshot_id: str
    status: SnapshotStatus
    data_kind: DataKind | None
    pit_labels: tuple[PitLabel, ...] | None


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
    run_id: str
    run_type: RunType


@dataclass(frozen=True)
class ScreenerRunResult:
    run_id: str
    snapshot_id: str
    rule_version: str | None
    pit_labels: tuple[PitLabel, ...] | None
    candidate_count: int | None


@dataclass(frozen=True)
class BacktestResult:
    run_id: str
    snapshot_id: str
    rule_version: str | None
    pit_labels: tuple[PitLabel, ...] | None
    trade_count: int | None


@dataclass(frozen=True)
class ResultRef:
    """Points at a stored result. ``synthetic`` is always stated, never implied."""

    run_id: str
    synthetic: bool
