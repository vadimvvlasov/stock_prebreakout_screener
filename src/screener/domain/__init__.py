"""Core domain types: shared enums and the PIT label set."""

from screener.domain.enums import (
    AdjustmentMode,
    BarQuality,
    CandidateState,
    CheckStatus,
    CorporateActionType,
    FetchOutcome,
    MandatoryCheckId,
    PitLabel,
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
    "FetchOutcome",
    "MandatoryCheckId",
    "PitCoverageInputs",
    "PitLabel",
    "PitLabelSet",
    "TradeOutcome",
    "UniverseSource",
    "compute_pit_labels",
]
