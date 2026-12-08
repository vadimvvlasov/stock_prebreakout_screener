"""Normalized run requests: one JSON form and one hash for equality (ADR-035).

The normalized form has sorted keys, ISO dates and no run type, so key order,
date formatting and JSON whitespace of the original request do not matter.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date
from typing import Any

from screener.services.models import RunRequest


def canonical_json(params: Mapping[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def params_hash(params: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()


def normalized_request(request: RunRequest) -> dict[str, Any]:
    """JSON-ready params (dates as ISO strings, no ``run_type`` key)."""
    data = asdict(request)
    data.pop("run_type")
    return {k: v.isoformat() if isinstance(v, date) else v for k, v in data.items()}


def request_hash(request: RunRequest) -> str:
    return params_hash(normalized_request(request))
