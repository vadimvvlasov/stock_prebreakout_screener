"""``candidates.parquet`` and ``screen.json``: schema and deterministic writing (#57).

One row per evaluated ticker. Column names are the snake_case names of ADR-016
(flattened where nested, one block per benchmark role: ``spy_``, ``sector_``,
``industry_``); kinds follow its table (fractions stay fractions). Unknown is
null, never 0 and never NaN. Column order and types are fixed and the files
carry no wall-clock value, so the same rows give byte-identical files.

Columns, by spec section 17 item: identity (``ticker``, ``name``, ``exchange``,
``sector``, ``industry``), ``close``, ``close_date``, ``dollar_volume_20d``,
benchmark ETF tickers and ``industry_etf_missing``, ``base_weeks``, the score
(``score_total`` and ``score_<group>`` for the six ADR-015 groups), base
(``resistance``, ``lowest_low``, ``base_depth``, ``resistance_touches``),
rising lows (``n_lows``, ``positive_share``), price position (``position``,
``distance_to_resistance``), volatility, volume, relative strength per role,
``correction_resilience`` (check status, ``not_applicable`` when untestable),
``state``, ``mandatory_passed``, ``failed_check_ids`` and ``reasons``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from screener.execution.trades_table import clean
from screener.features.score import GROUPS

CANDIDATES_FILE = "candidates.parquet"
SCREEN_FILE = "screen.json"
ROLES = ("spy", "sector", "industry")
ROLE_FIELDS = (
    "return_6m",
    "return_12m",
    "margin_6m",
    "margin_12m",
    "rs_distance_from_high",
    "rs_slope",
)

_STR, _DATE, _F64, _BOOL, _INT = (
    pa.string(),
    pa.date32(),
    pa.float64(),
    pa.bool_(),
    pa.int64(),
)

CANDIDATES_SCHEMA = pa.schema(
    [
        ("ticker", _STR),
        ("name", _STR),
        ("exchange", _STR),
        ("sector", _STR),
        ("industry", _STR),
        ("close_date", _DATE),
        ("close", _F64),
        ("dollar_volume_20d", _F64),
        ("spy_etf_ticker", _STR),
        ("sector_etf_ticker", _STR),
        ("industry_etf_ticker", _STR),
        ("industry_etf_missing", _BOOL),
        ("base_weeks", _INT),
        ("score_total", _F64),
        *[(f"score_{group}", _F64) for group in GROUPS],
        ("resistance", _F64),
        ("lowest_low", _F64),
        ("base_depth", _F64),
        ("resistance_touches", _INT),
        ("n_lows", _INT),
        ("positive_share", _F64),
        ("position", _F64),
        ("distance_to_resistance", _F64),
        ("atr_pct_first_third", _F64),
        ("atr_pct_last_third", _F64),
        ("up_down_ratio", _F64),
        ("declining_share", _F64),
        ("mean_pullback_rel", _F64),
        ("stock_return_6m", _F64),
        ("stock_return_12m", _F64),
        *[(f"{role}_{name}", _F64) for role in ROLES for name in ROLE_FIELDS],
        ("correction_resilience", _STR),
        ("state", _STR),
        ("mandatory_passed", _BOOL),
        ("failed_check_ids", pa.list_(_STR)),
        ("reasons", _STR),
    ]
)


def write_candidates(rows: Sequence[Mapping[str, Any]], output_dir: Path) -> Path:
    """Write ``candidates.parquet`` under ``output_dir`` (created if missing)."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    columns = {
        field.name: [clean(row.get(field.name)) for row in rows]
        for field in CANDIDATES_SCHEMA
    }
    table = pa.table(columns, schema=CANDIDATES_SCHEMA)
    path = output_dir / CANDIDATES_FILE
    pq.write_table(table, path, compression="snappy")
    return path


def render_screen_json(summary: Mapping[str, Any]) -> str:
    """Stable JSON text: sorted keys, ``indent=2``, trailing newline, no NaN."""
    return json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n"


def write_screen_json(summary: Mapping[str, Any], output_dir: Path) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / SCREEN_FILE
    path.write_text(render_screen_json(summary), encoding="utf-8")
    return path


def finite_or_none(value: object) -> float | None:
    """A finite real as float; None, NaN, infinity and non-numbers as None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        if hasattr(value, "item") and not isinstance(value, (str, bytes)):
            return finite_or_none(value.item())  # numpy scalar
        return None
    number = float(value)
    return number if math.isfinite(number) else None
