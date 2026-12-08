"""JSON forms of the stored value objects (``jsonb`` columns), both directions.

Decoding re-runs every dataclass invariant, so a row that no longer fits the
schema fails loudly instead of being served half-valid.
"""

from typing import Any

from pydantic import TypeAdapter

from screener.services.models import Provenance
from screener.services.results import (
    BacktestSummary,
    CandidateDetail,
    ScreenerSummary,
    Trade,
)

_ADAPTERS: dict[type, TypeAdapter] = {
    cls: TypeAdapter(cls)
    for cls in (Provenance, CandidateDetail, Trade, ScreenerSummary, BacktestSummary)
}


def to_json(value: object) -> dict[str, Any]:
    return _ADAPTERS[type(value)].dump_python(value, mode="json")


def from_json[T](cls: type[T], data: object) -> T:
    return _ADAPTERS[cls].validate_python(data)
