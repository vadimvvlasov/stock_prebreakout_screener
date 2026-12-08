"""Params JSON: canonical hash, and the run request encoded to / decoded from it."""

from collections.abc import Mapping
from datetime import date
from typing import Any

from screener.services.errors import InvalidRunParamsError
from screener.services.models import (
    BacktestRunRequest,
    RunRequest,
    RunType,
    ScreenerRunRequest,
)
from screener.services.normalize import canonical_json, params_hash
from screener.services.normalize import normalized_request as encode_request

__all__ = ["canonical_json", "decode_request", "encode_request", "params_hash"]


def decode_request(run_type: RunType, params: Mapping[str, Any]) -> RunRequest:
    """Rebuild the request; anything malformed is ``InvalidRunParamsError``."""
    try:
        if run_type is RunType.SCREENER:
            return ScreenerRunRequest(
                snapshot_id=_text(params["snapshot_id"]),
                rule_set_version_id=_text(params["rule_set_version_id"]),
                as_of_date=date.fromisoformat(_text(params["as_of_date"])),
            )
        return BacktestRunRequest(
            snapshot_id=_text(params["snapshot_id"]),
            rule_set_version_id=_text(params["rule_set_version_id"]),
            execution_model_version_id=_text(params["execution_model_version_id"]),
            start_date=date.fromisoformat(_text(params["start_date"])),
            end_date=date.fromisoformat(_text(params["end_date"])),
        )
    except (KeyError, TypeError, ValueError):
        raise InvalidRunParamsError from None


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError
    return value
