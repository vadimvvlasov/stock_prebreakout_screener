"""Build the provenance stored with a run at creation (spec 11.1, ADR-035)."""

from dataclasses import dataclass

from screener.services.models import (
    BacktestRunRequest,
    PitInfo,
    Provenance,
    RunRequest,
    ScreenerRunRequest,
    SnapshotInfo,
)


@dataclass(frozen=True)
class BuildInfo:
    """Facts about the running build. ``None`` when the build does not say."""

    algorithm_commit: str | None = None


class ProvenanceBuilder:
    """Copies what the snapshot, the request and the build state; invents nothing.

    ``rule_version`` is the rule-set version id until the registry (#157) gives
    versions a readable name.
    """

    def __init__(self, build: BuildInfo) -> None:
        self._build = build

    def build(self, request: RunRequest, snapshot: SnapshotInfo) -> Provenance:
        screener = request if isinstance(request, ScreenerRunRequest) else None
        backtest = request if isinstance(request, BacktestRunRequest) else None
        return Provenance(
            snapshot_id=snapshot.snapshot_id,
            snapshot_hash=snapshot.snapshot_hash,
            provider_id=snapshot.provider_id,
            provider_version=snapshot.provider_version,
            universe_snapshot_id=snapshot.universe_snapshot_id,
            rule_set_version_id=request.rule_set_version_id,
            rule_version=request.rule_set_version_id,
            execution_model_version_id=backtest.execution_model_version_id if backtest else None,
            algorithm_commit=self._build.algorithm_commit,
            as_of_date=screener.as_of_date if screener else None,
            start_date=backtest.start_date if backtest else None,
            end_date=backtest.end_date if backtest else None,
            data_through=snapshot.data_through,
            adjustment_mode=snapshot.adjustment_mode,
            data_kind=snapshot.data_kind,
            pit=PitInfo(snapshot.pit_labels, snapshot.pit_limitations),
            data_quality=snapshot.data_quality,
        )
