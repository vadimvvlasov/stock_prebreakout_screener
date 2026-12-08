"""Shared response pieces: units in descriptions, page info, provenance."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from screener.api.enum_mapping import (
    ADJUSTMENT_MODE,
    DATA_KIND,
    ApiAdjustmentMode,
    ApiDataKind,
    PitStatus,
    map_value,
    pit_labels,
    pit_status,
)
from screener.services.models import DataKind, PitLabel, Provenance
from screener.services.queries import Page


class ApiModel(BaseModel):
    """Responses are closed: no extra fields, every field always present."""

    model_config = ConfigDict(extra="forbid")


class RequestModel(BaseModel):
    """Requests reject unknown fields (422)."""

    model_config = ConfigDict(extra="forbid")


# Kinds of unitless numbers (ADR-016 table, extended by ADR-035). The UI formats
# by kind, so the kind is repeated in every such field's description.
def fraction(text: str) -> str:
    return f"{text} Kind: fraction (decimal share, 0.25 = 25%)."


def multiple(text: str) -> str:
    return f"{text} Kind: multiple (ratio of two like quantities, 1.4 = 1.4 times)."


def slope(text: str, unit: str) -> str:
    return f"{text} Kind: slope ({unit})."


def r_multiple(text: str) -> str:
    return multiple(f"{text} In R, the initial risk per share (entry - stop).")


PRICE = "Price in the instrument's currency."


class PageInfo(ApiModel):
    limit: int
    next_cursor: str | None = Field(description="Opaque; pass back unchanged as `cursor`.")
    has_more: bool

    @classmethod
    def of(cls, page: Page) -> "PageInfo":
        return cls(limit=page.limit, next_cursor=page.next_cursor, has_more=page.has_more)


class PitOut(ApiModel):
    labels: list[PitLabel] | None = Field(
        description="Domain PIT labels as they are (ADR-016); null when the snapshot did not say."
    )
    limitations: list[str] | None
    status: PitStatus = Field(description="Spec 11.2 summary derived from `labels` (ADR-035).")


class DataQualityOut(ApiModel):
    symbols: int
    failed_symbols: int
    expected_sessions: int
    present_sessions: int


class ProvenanceOut(ApiModel):
    """ADR-016 provenance plus the spec 11.1 fields listed in ADR-035."""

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
    adjustment_mode: ApiAdjustmentMode | None
    data_kind: ApiDataKind | None
    synthetic: bool | None
    pit: PitOut
    data_quality_summary: DataQualityOut | None

    @classmethod
    def of(cls, p: Provenance) -> "ProvenanceOut":
        quality = p.data_quality
        return cls(
            snapshot_id=p.snapshot_id,
            snapshot_hash=p.snapshot_hash,
            provider_id=p.provider_id,
            provider_version=p.provider_version,
            universe_snapshot_id=p.universe_snapshot_id,
            rule_set_version_id=p.rule_set_version_id,
            rule_version=p.rule_version,
            execution_model_version_id=p.execution_model_version_id,
            algorithm_commit=p.algorithm_commit,
            as_of_date=p.as_of_date,
            start_date=p.start_date,
            end_date=p.end_date,
            data_through=p.data_through,
            adjustment_mode=map_value(ADJUSTMENT_MODE, p.adjustment_mode),
            data_kind=map_value(DATA_KIND, p.data_kind),
            synthetic=None if p.data_kind is None else p.data_kind is DataKind.SYNTHETIC,
            pit=PitOut(
                labels=pit_labels(p.pit.labels),
                limitations=None if p.pit.limitations is None else list(p.pit.limitations),
                status=pit_status(p.pit.labels, p.pit.limitations),
            ),
            data_quality_summary=None
            if quality is None
            else DataQualityOut(
                symbols=quality.symbols,
                failed_symbols=quality.failed_symbols,
                expected_sessions=quality.expected_sessions,
                present_sessions=quality.present_sessions,
            ),
        )
