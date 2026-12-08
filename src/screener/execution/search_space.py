"""Search-space config for the Optuna study (task 60).

The JSON file lists parameters; each has a unique ``name``, a ``type`` (``int``,
``float``, ``categorical``), ``low``/``high`` (int, float) or ``choices``
(categorical) and an optional ``log`` flag (int, float). Any inconsistency
raises ``ValueError`` naming the parameter. No Optuna import here.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

PARAM_TYPES = ("int", "float", "categorical")
RESERVED_NAMES = ("number", "state", "value", "error")
_SCALARS = (str, int, float, bool, type(None))


@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str
    low: float | None = None
    high: float | None = None
    log: bool = False
    choices: tuple[Any, ...] | None = None


@dataclass(frozen=True)
class SearchSpace:
    params: tuple[ParamSpec, ...]


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _bounds(name: str, kind: str, entry: dict[str, Any]) -> ParamSpec:
    low, high, log = entry.get("low"), entry.get("high"), entry.get("log", False)
    if "choices" in entry:
        raise ValueError(f"parameter {name!r}: choices only for categorical")
    if type(log) is not bool:
        raise ValueError(f"parameter {name!r}: log must be true or false")
    for label, value in (("low", low), ("high", high)):
        if not _is_number(value) or not math.isfinite(value):
            raise ValueError(f"parameter {name!r}: {label} must be a finite number")
        if kind == "int" and not isinstance(value, int):
            raise ValueError(f"parameter {name!r}: {label} must be an integer")
    if low > high:
        raise ValueError(f"parameter {name!r}: low {low} > high {high}")
    if log and low <= 0:
        raise ValueError(f"parameter {name!r}: log needs low > 0, got {low}")
    return ParamSpec(name, kind, low=low, high=high, log=log)


def _categorical(name: str, entry: dict[str, Any]) -> ParamSpec:
    if any(k in entry for k in ("low", "high", "log")):
        raise ValueError(f"parameter {name!r}: low/high/log not for categorical")
    choices = entry.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError(f"parameter {name!r}: choices must be a non-empty list")
    if not all(isinstance(c, _SCALARS) for c in choices):
        raise ValueError(f"parameter {name!r}: choices must be scalar values")
    if any(isinstance(c, float) and not math.isfinite(c) for c in choices):
        raise ValueError(f"parameter {name!r}: choices must be finite")
    if len(set(choices)) != len(choices):
        raise ValueError(f"parameter {name!r}: duplicate choices")
    return ParamSpec(name, "categorical", choices=tuple(choices))


def _param(entry: object, seen: set[str]) -> ParamSpec:
    if not isinstance(entry, dict):
        raise ValueError(f"parameter entry must be an object, got {entry!r}")  # noqa: TRY004 - ValueError by contract
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"parameter name must be a non-empty string: {entry!r}")
    if name in seen:
        raise ValueError(f"parameter {name!r}: duplicate name")
    if name in RESERVED_NAMES:
        raise ValueError(f"parameter {name!r}: reserved name {RESERVED_NAMES}")
    kind = entry.get("type")
    if kind not in PARAM_TYPES:
        raise ValueError(f"parameter {name!r}: unknown type {kind!r}")
    allowed = {"name", "type", "low", "high", "log", "choices"}
    extra = set(entry) - allowed
    if extra:
        raise ValueError(f"parameter {name!r}: unknown keys {sorted(extra)}")
    seen.add(name)
    return (
        _categorical(name, entry)
        if kind == "categorical"
        else _bounds(name, kind, entry)
    )


def parse_search_space(text: str) -> SearchSpace:
    """Parse and validate the JSON config text; raise ``ValueError`` if invalid."""
    data = json.loads(text)
    entries = data.get("parameters") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("search space must list at least one parameter")
    seen: set[str] = set()
    return SearchSpace(tuple(_param(entry, seen) for entry in entries))
