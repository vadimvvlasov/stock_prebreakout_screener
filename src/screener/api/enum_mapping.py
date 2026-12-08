"""The one table from service/domain values to API enum values (ADR-035).

An unmapped value raises ``UnmappedValueError``; the API answers 500 instead
of passing an unknown value through.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum

from screener.services.models import AdjustmentMode, DataKind, PitLabel


class UnmappedValueError(Exception):
    """A domain or service value has no API value. Never shown to clients."""


class ApiAdjustmentMode(StrEnum):
    PROVIDER_NATIVE = "provider_native"
    SPLIT_ADJUSTED = "split_adjusted"
    SPLIT_AND_DIVIDEND_ADJUSTED = "split_and_dividend_adjusted"


class ApiDataKind(StrEnum):
    MARKET = "market"
    SYNTHETIC = "synthetic"


class PitStatus(StrEnum):
    """Spec 11.2 summary value, derived from the labels (ADR-035)."""

    POINT_IN_TIME_COMPLETE = "point_in_time_complete"
    POINT_IN_TIME_PARTIAL = "point_in_time_partial"
    SURVIVORSHIP_BIASED = "survivorship_biased"
    UNVERIFIED = "unverified"


ADJUSTMENT_MODE: Mapping[AdjustmentMode, ApiAdjustmentMode] = {
    AdjustmentMode.RAW: ApiAdjustmentMode.PROVIDER_NATIVE,
    AdjustmentMode.SPLIT_ADJUSTED: ApiAdjustmentMode.SPLIT_ADJUSTED,
    AdjustmentMode.TOTAL_RETURN: ApiAdjustmentMode.SPLIT_AND_DIVIDEND_ADJUSTED,
}

DATA_KIND: Mapping[DataKind, ApiDataKind] = {
    DataKind.REAL: ApiDataKind.MARKET,
    DataKind.SYNTHETIC: ApiDataKind.SYNTHETIC,
}


def map_value[K, V](table: Mapping[K, V], value: K | None) -> V | None:
    """``None`` stays ``None`` (unknown); a value missing from the table raises."""
    if value is None:
        return None
    try:
        return table[value]
    except (KeyError, TypeError):
        raise UnmappedValueError from None


def pit_labels(labels: Sequence[PitLabel] | None) -> list[PitLabel] | None:
    """The domain labels as they are (ADR-016); an unknown label raises."""
    if labels is None:
        return None
    if not all(isinstance(label, PitLabel) for label in labels):
        raise UnmappedValueError
    return list(labels)


def pit_status(
    labels: Sequence[PitLabel] | None, limitations: Sequence[str] | None
) -> PitStatus:
    """``None`` -> unverified; ``SURVIVORSHIP_BIASED`` -> survivorship_biased;
    ``PIT_PARTIAL`` -> point_in_time_partial; ``PIT_COMPLETE`` alone with no
    limitation -> point_in_time_complete; any other set -> unverified.
    ``PIT_COMPLETE`` next to another label or a limitation is a contradiction
    and raises: it is never shown."""
    if labels is None:
        return PitStatus.UNVERIFIED
    found = set(pit_labels(labels) or ())
    if PitLabel.PIT_COMPLETE in found and (len(found) > 1 or limitations):
        raise UnmappedValueError
    if PitLabel.SURVIVORSHIP_BIASED in found:
        return PitStatus.SURVIVORSHIP_BIASED
    if PitLabel.PIT_PARTIAL in found:
        return PitStatus.POINT_IN_TIME_PARTIAL
    if found == {PitLabel.PIT_COMPLETE}:
        return PitStatus.POINT_IN_TIME_COMPLETE
    return PitStatus.UNVERIFIED
