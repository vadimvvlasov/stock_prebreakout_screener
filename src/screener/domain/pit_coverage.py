"""Turn three run facts into one valid PIT label set. Unknown fails safe."""

from dataclasses import dataclass
from enum import StrEnum

from screener.domain.enums import PitLabel
from screener.domain.pit import PitLabelSet


class UniverseSource(StrEnum):
    CURRENT_LIST = "current_list"
    RECONSTRUCTED_PARTIAL = "reconstructed_partial"
    RECONSTRUCTED_COMPLETE = "reconstructed_complete"
    UNKNOWN = "unknown"


class ClassificationSource(StrEnum):
    HISTORICAL = "historical"
    CURRENT = "current"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PitCoverageInputs:
    """Run facts. `prices_complete`: True confirmed, False known gaps, None unchecked."""

    universe_source: UniverseSource
    prices_complete: bool | None
    classification_source: ClassificationSource

    def __post_init__(self) -> None:
        if not isinstance(self.universe_source, UniverseSource):
            raise TypeError(
                f"universe_source must be UniverseSource, got "
                f"{type(self.universe_source).__name__}: {self.universe_source!r}"
            )
        if self.prices_complete is not None and not isinstance(
            self.prices_complete, bool
        ):
            raise TypeError(
                f"prices_complete must be bool or None, got "
                f"{type(self.prices_complete).__name__}: {self.prices_complete!r}"
            )
        if not isinstance(self.classification_source, ClassificationSource):
            raise TypeError(
                f"classification_source must be ClassificationSource, got "
                f"{type(self.classification_source).__name__}: "
                f"{self.classification_source!r}"
            )


_UNIVERSE_LABELS = {
    UniverseSource.CURRENT_LIST: PitLabel.SURVIVORSHIP_BIASED,
    UniverseSource.UNKNOWN: PitLabel.SURVIVORSHIP_BIASED,
    UniverseSource.RECONSTRUCTED_PARTIAL: PitLabel.PIT_PARTIAL,
}
_CLASSIFICATION_LABELS = {
    ClassificationSource.CURRENT: PitLabel.GICS_HISTORICAL_UNAVAILABLE,
    ClassificationSource.UNKNOWN: PitLabel.GICS_HISTORICAL_UNAVAILABLE,
}


def compute_pit_labels(inputs: PitCoverageInputs) -> PitLabelSet:
    labels: set[PitLabel] = set()
    if inputs.universe_source in _UNIVERSE_LABELS:
        labels.add(_UNIVERSE_LABELS[inputs.universe_source])
    if inputs.prices_complete is not True:
        labels.add(PitLabel.DATA_COVERAGE_INCOMPLETE)
    if inputs.classification_source in _CLASSIFICATION_LABELS:
        labels.add(_CLASSIFICATION_LABELS[inputs.classification_source])
    return PitLabelSet(labels or {PitLabel.PIT_COMPLETE})
