"""Params JSON: canonical hash, and the run request encoded to / decoded from it."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date
from typing import Any

from screener.services.errors import InvalidRunParamsError
from screener.services.models import (
    BacktestRunRequest,
    RunRequest,
    RunType,
    ScreenerRunRequest,
)


def canonical_json(params: Mapping[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def params_hash(params: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()


def encode_request(request: RunRequest) -> dict[str, Any]:
    """JSON-ready params for ``enqueue`` (dates as ISO strings, no run_type key)."""
    data = asdict(request)
    data.pop("run_type")
    return {k: v.isoformat() if isinstance(v, date) else v for k, v in data.items()}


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
