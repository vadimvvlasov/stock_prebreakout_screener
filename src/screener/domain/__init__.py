"""Core domain types: shared enums and the PIT label set."""

from screener.domain.enums import (
    AdjustmentMode,
    BarQuality,
    CandidateState,
    CheckStatus,
    CorporateActionType,
    EntryStatus,
    FetchOutcome,
    MandatoryCheckId,
    PitLabel,
    SimulationStatus,
    TradeOutcome,
)
from screener.domain.pit import PitLabelSet
from screener.domain.pit_coverage import (
    ClassificationSource,
    PitCoverageInputs,
    UniverseSource,
    compute_pit_labels,
)

__all__ = [
    "AdjustmentMode",
    "BarQuality",
    "CandidateState",
    "CheckStatus",
    "ClassificationSource",
    "CorporateActionType",
    "EntryStatus",
    "FetchOutcome",
    "MandatoryCheckId",
    "PitCoverageInputs",
    "PitLabel",
    "PitLabelSet",
    "SimulationStatus",
    "TradeOutcome",
    "UniverseSource",
    "compute_pit_labels",
]
