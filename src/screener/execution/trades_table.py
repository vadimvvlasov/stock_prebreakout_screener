"""``trades.parquet``: schema, rows and deterministic writing (task 52).

One row per signal. Empty values are null, never 0 or NaN. Column order and
types are fixed, so the same rows give byte-identical files.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from enum import Enum
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from screener.execution.trade_result import VALUE_FIELDS

TRADES_FILE = "trades.parquet"
PENDING = "pending"

_STR, _DATE, _F64, _BOOL = pa.string(), pa.date32(), pa.float64(), pa.bool_()
TRADES_SCHEMA = pa.schema(
    [
        ("ticker", _STR),
        ("signal_date", _DATE),
        ("entry_date", _DATE),
        ("entry_status", _STR),
        ("simulation_status", _STR),
        ("outcome", _STR),
        ("exit_date", _DATE),
        ("signal_close", _F64),
        ("resistance", _F64),
        ("weekly_atr", _F64),
        ("entry", _F64),
        ("stop", _F64),
        ("risk", _F64),
        ("target", _F64),
        ("exit_price", _F64),
        *[(name, _F64) for name in VALUE_FIELDS],
        ("score", _F64),
        ("snapshot_id", _STR),
        ("parameter_set_id", _STR),
        ("rule_version", _STR),
        ("execution_model_version", _STR),
        ("dividends_checked", _BOOL),
        ("events_checked", _BOOL),
    ]
)


def clean(value: Any) -> Any:
    """NaN and None become None; enums become their string value."""
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "item") and not isinstance(value, dt.date):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def write_trades(rows: Sequence[dict[str, Any]], output_dir: Path) -> Path:
    """Write ``trades.parquet`` under ``output_dir`` (created if missing)."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    columns = {
        field.name: [clean(row.get(field.name)) for row in rows]
        for field in TRADES_SCHEMA
    }
    table = pa.table(columns, schema=TRADES_SCHEMA)
    path = output_dir / TRADES_FILE
    pq.write_table(table, path, compression="snappy")
    return path
