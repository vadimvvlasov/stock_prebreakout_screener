"""``trials.parquet`` for the Optuna study (task 60): one row per trial.

Columns: ``number``, ``state``, ``value``, one column per search-space
parameter (in config order), ``error``. No timestamps (not deterministic).
Categorical values that are not all strings are stored as JSON text. The same
records give a byte-identical file.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from screener.execution.search_space import ParamSpec, SearchSpace

TRIALS_FILE = "trials.parquet"
COMPLETE = "COMPLETE"
FAIL = "FAIL"


@dataclass(frozen=True)
class TrialRecord:
    number: int
    state: str
    value: float | None
    params: Mapping[str, Any]
    error: str | None


def _column_type(spec: ParamSpec) -> pa.DataType:
    if spec.type == "int":
        return pa.int64()
    if spec.type == "float":
        return pa.float64()
    return pa.string()


def _cell(spec: ParamSpec, value: Any) -> Any:
    if spec.type != "categorical" or value is None:
        return value
    if all(isinstance(c, str) for c in spec.choices or ()):
        return value
    return json.dumps(value)


def write_trials(
    records: Sequence[TrialRecord], space: SearchSpace, output_dir: Path
) -> Path:
    fields = [("number", pa.int64()), ("state", pa.string()), ("value", pa.float64())]
    columns: dict[str, list[Any]] = {
        "number": [r.number for r in records],
        "state": [r.state for r in records],
        "value": [r.value for r in records],
    }
    for spec in space.params:
        fields.append((spec.name, _column_type(spec)))
        columns[spec.name] = [_cell(spec, r.params.get(spec.name)) for r in records]
    fields.append(("error", pa.string()))
    columns["error"] = [r.error for r in records]
    table = pa.table(columns, schema=pa.schema(fields))
    path = Path(output_dir) / TRIALS_FILE
    pq.write_table(table, path, compression="snappy")
    return path
