"""One-parameter sensitivity runner (task 62, ADR-030).

Sweeps one parameter over a grid with all other parameters fixed at their
baseline, runs an injected backtest once per grid value (in grid order, no
feature cache) and reports the ADR-024 metrics per value, their deltas versus
the baseline row and, for one chosen metric, how much it changes between
neighbouring grid values. Pure: no clock, no network; the only file I/O is
``write_sensitivity``. There is no pass/fail threshold: the summary reports
numbers only.

Given a ``WalkForwardSplit``, data is read once through the OOS holdout guard
(ADR-027) over the in-sample range; ``final_evaluation`` is never passed.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa

from screener.calendars.protocol import TradingCalendar
from screener.domain.oos_guard import AuditSink, Clock, RangeReader
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, WalkForwardSplit
from screener.execution.backtest_metrics import compute_backtest_metrics
from screener.execution.feature_ablation import METRICS, metric_values
from screener.execution.in_sample_data import InSampleInputError, read_in_sample

SENSITIVITY_FILE = "parameter_sensitivity.json"
MIN_GRID_POINTS = 3
NOTE = (
    "Few closed trades make differences between neighbouring grid values noise; "
    "read every change next to its executed count. No threshold is applied."
)

Trades = pd.DataFrame | pa.Table
SensitivityBacktest = Callable[[Any, Mapping[str, float]], Trades]


class SensitivityInputError(ValueError):
    """The sensitivity inputs are invalid; the message names the cause."""


class SensitivityRunError(RuntimeError):
    """The backtest failed for one grid value; the run is aborted."""


@dataclass(frozen=True)
class SensitivityRow:
    """One grid value: its metric values and deltas versus the baseline row."""

    value: float
    is_baseline: bool
    values: Mapping[str, float | None]
    deltas: Mapping[str, float | None]


@dataclass(frozen=True)
class PointChange:
    """The chosen metric at one grid value and its change to the neighbours."""

    value: float
    metric: float | None
    neighbour_change: float | None
    executed: float | None


@dataclass(frozen=True)
class SensitivitySummary:
    metric_at_baseline: float | None
    neighbour_change_at_baseline: float | None
    max_neighbour_change: float | None
    max_neighbour_change_at: float | None
    metric_range: float | None
    null_points: int  # a count: with every point null it equals the grid length
    points: tuple[PointChange, ...]


@dataclass(frozen=True)
class SensitivityResult:
    snapshot_id: str
    parameter_set_id: str
    pit_labels: PitLabelSet
    swept: str
    baseline: Mapping[str, float]
    grid: tuple[float, ...]
    stability_metric: str
    rows: tuple[SensitivityRow, ...]
    summary: SensitivitySummary
    data_range: DateRange | None
    note: str = NOTE


# --- validation -----------------------------------------------------------------


def _is_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float)


def _check_ids(snapshot_id: str, parameter_set_id: str) -> None:
    for name, value in (
        ("snapshot_id", snapshot_id),
        ("parameter_set_id", parameter_set_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise SensitivityInputError(f"{name} must be a non-empty string")


def _check_baseline(baseline: Mapping[str, float]) -> dict[str, float]:
    if not baseline:
        raise SensitivityInputError("baseline parameter set is empty")
    for name, value in baseline.items():
        if not _is_number(value):
            raise SensitivityInputError(f"baseline value of {name} is not a number")
        if not math.isfinite(value):
            raise SensitivityInputError(
                f"baseline value of {name} is not finite: {value!r}"
            )
    return dict(baseline)


def _check_grid(
    grid: Sequence[float], base_value: float, name: str
) -> tuple[float, ...]:
    if isinstance(grid, str) or not isinstance(grid, Sequence):
        raise SensitivityInputError("grid must be a sequence of numbers")
    for value in grid:
        if not _is_number(value) or not math.isfinite(value):
            raise SensitivityInputError(
                f"grid holds a NaN, infinite, bool or non-numeric value: {value!r}"
            )
    if len(grid) < MIN_GRID_POINTS:
        raise SensitivityInputError(
            f"grid too short: {len(grid)} values, need at least {MIN_GRID_POINTS}"
        )
    for before, after in itertools.pairwise(grid):
        if after == before:
            raise SensitivityInputError(f"grid has a duplicate value {after!r}")
        if after < before:
            raise SensitivityInputError(
                f"grid is unsorted: {after!r} follows {before!r}"
            )
    if base_value not in grid:
        raise SensitivityInputError(
            f"baseline value {base_value!r} of {name} is missing from the grid"
        )
    return tuple(grid)


# --- stability ------------------------------------------------------------------


def _delta(value: float | None, base: float | None) -> float | None:
    if value is None or base is None:
        return None
    return value - base


def neighbour_changes(series: Sequence[float | None]) -> list[float | None]:
    """Largest absolute difference to the adjacent points; null neighbours skipped."""
    out: list[float | None] = []
    for i, here in enumerate(series):
        diffs = [
            abs(here - series[j])
            for j in (i - 1, i + 1)
            if here is not None and 0 <= j < len(series) and series[j] is not None
        ]
        out.append(max(diffs) if diffs else None)
    return out


def _summarize(
    grid: tuple[float, ...],
    rows: Sequence[SensitivityRow],
    metric: str,
) -> SensitivitySummary:
    series = [r.values[metric] for r in rows]
    changes = neighbour_changes(series)
    points = tuple(
        PointChange(v, m, c, r.values["executed"])
        for v, m, c, r in zip(grid, series, changes, rows, strict=True)
    )
    base_i = next(i for i, r in enumerate(rows) if r.is_baseline)
    known = [m for m in series if m is not None]
    known_changes = [
        (c, v) for c, v in zip(changes, grid, strict=True) if c is not None
    ]
    # max() returns the first maximum: ties go to the lowest grid value
    top = max(known_changes, key=lambda cv: cv[0]) if known_changes else None
    return SensitivitySummary(
        metric_at_baseline=series[base_i],
        neighbour_change_at_baseline=changes[base_i],
        max_neighbour_change=None if top is None else top[0],
        max_neighbour_change_at=None if top is None else top[1],
        metric_range=max(known) - min(known) if known else None,
        null_points=len(series) - len(known),
        points=points,
    )


# --- runner ---------------------------------------------------------------------


def run_sensitivity(
    backtest: SensitivityBacktest,
    calendar: TradingCalendar,
    *,
    baseline: Mapping[str, float],
    swept: str,
    grid: Sequence[float],
    stability_metric: str,
    snapshot_id: str,
    parameter_set_id: str,
    pit_labels: PitLabelSet,
    split: WalkForwardSplit | None = None,
    reader: RangeReader[Any] | None = None,
    audit_sink: AuditSink | None = None,
    clock: Clock | None = None,
) -> SensitivityResult:
    """One backtest per grid value, in grid order; any failure aborts the run."""
    _check_ids(snapshot_id, parameter_set_id)
    base = _check_baseline(baseline)
    if swept not in base:
        raise SensitivityInputError(
            f"unknown swept parameter {swept!r}; known: {sorted(base)}"
        )
    if stability_metric not in METRICS:
        raise SensitivityInputError(
            f"unknown stability metric {stability_metric!r}; known: {list(METRICS)}"
        )
    values = _check_grid(grid, base[swept], swept)
    try:
        data, data_range = read_in_sample(split, reader, audit_sink, clock)
    except InSampleInputError as exc:
        raise SensitivityInputError(str(exc)) from exc
    base_values: dict[str, float | None] = {}
    rows: list[SensitivityRow] = []
    for value in values:
        is_base = value == base[swept]
        try:
            trades = backtest(data, {**base, swept: value})
            metrics = metric_values(compute_backtest_metrics(trades, calendar))
        except Exception as exc:
            raise SensitivityRunError(
                f"backtest failed for {swept}={value!r}: {exc}"
            ) from exc
        if is_base:
            base_values = metrics
        rows.append(SensitivityRow(value, is_base, metrics, {}))
    rows = [
        SensitivityRow(
            r.value,
            r.is_baseline,
            r.values,
            {m: _delta(r.values[m], base_values[m]) for m in METRICS},
        )
        for r in rows
    ]
    return SensitivityResult(
        snapshot_id,
        parameter_set_id,
        pit_labels,
        swept,
        base,
        values,
        stability_metric,
        tuple(rows),
        _summarize(values, rows, stability_metric),
        data_range,
    )


# --- output ---------------------------------------------------------------------


def render_sensitivity(result: SensitivityResult) -> str:
    """Deterministic JSON text (sorted keys, no NaN)."""
    s = result.summary
    rng = result.data_range
    payload = {
        "snapshot_id": result.snapshot_id,
        "parameter_set_id": result.parameter_set_id,
        "pit_labels": [label.name for label in result.pit_labels],
        "swept": result.swept,
        "baseline": dict(result.baseline),
        "grid": list(result.grid),
        "stability_metric": result.stability_metric,
        "data_range": None
        if rng is None
        else [rng.start.isoformat(), rng.end.isoformat()],
        "metrics": list(METRICS),
        "note": result.note,
        "rows": [
            {
                "value": r.value,
                "is_baseline": r.is_baseline,
                "values": dict(r.values),
                "deltas": dict(r.deltas),
            }
            for r in result.rows
        ],
        "summary": {
            "metric_at_baseline": s.metric_at_baseline,
            "neighbour_change_at_baseline": s.neighbour_change_at_baseline,
            "max_neighbour_change": s.max_neighbour_change,
            "max_neighbour_change_at": s.max_neighbour_change_at,
            "metric_range": s.metric_range,
            "null_points": s.null_points,
            "points": [
                {
                    "value": p.value,
                    "metric": p.metric,
                    "neighbour_change": p.neighbour_change,
                    "executed": p.executed,
                }
                for p in s.points
            ],
        },
    }
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"


def write_sensitivity(result: SensitivityResult, output_dir: Path) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / SENSITIVITY_FILE
    path.write_text(render_sensitivity(result), encoding="utf-8")
    return path
