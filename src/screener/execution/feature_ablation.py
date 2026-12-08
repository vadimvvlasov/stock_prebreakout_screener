"""Feature group ablation runner (task 61, ADR-029).

Re-runs an injected backtest once with the baseline weights and once per score
group with that group's weight set to 0 (others unchanged, no renormalization),
and compares the ADR-024 metrics with the baseline. Pure: no file I/O except
``write_ablation``, no clock, no network.

The backtest function gets the data, the weights and a shared ``FeatureCache``.
It must give the same weights to window selection (``ScoredWeekSource``) and to
the reported score (``run_backtest``), and pass ``cache.inputs`` as the
``inputs_cache`` of the week source and the cache's outperformance and
corrections wrappers as the daily sources, so features are computed once for
all runs.

Given a ``WalkForwardSplit``, data is read once through the OOS holdout guard
(ADR-027) over the in-sample range; ``final_evaluation`` is never passed.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa

from screener.calendars.protocol import TradingCalendar
from screener.domain.oos_guard import AuditSink, Clock, OosHoldoutGuard, RangeReader
from screener.domain.pit import PitLabelSet
from screener.domain.walk_forward import DateRange, WalkForwardSplit
from screener.execution.backtest_metrics import (
    BacktestMetrics,
    compute_backtest_metrics,
)
from screener.features.benchmark_corrections import CorrectionsResult
from screener.features.benchmark_outperformance import OutperformanceResult
from screener.features.score import DEFAULT_WEIGHTS, GROUPS
from screener.features.score_panel import (
    CorrectionsSource,
    InputsCache,
    OutperformanceSource,
)

BASELINE = "baseline"
ABLATION_FILE = "feature_ablation.json"
NOTE = (
    "The score only ranks candidates and selects the base window; it does not "
    "gate trades. A zero delta therefore does not mean the group is useless."
)
METRICS = (
    "signals",
    "executed",
    "reach_2r_share",
    "stop_rate",
    "time_exit_rate",
    "net_r_mean",
    "net_r_median",
    "max_drawdown_r",
)

Trades = pd.DataFrame | pa.Table


class AblationInputError(ValueError):
    """The ablation inputs are invalid; the message names the cause."""


class _Memo:
    """Remembers ``inner.get(ticker, date)`` answers (``None`` included)."""

    def __init__(self, inner: Any, store: dict[tuple[str, dt.date], Any]) -> None:
        self._inner = inner
        self._store = store

    def get(self, ticker: str, decision_date: dt.date) -> Any:
        key = (ticker, decision_date)
        if key not in self._store:
            self._store[key] = self._inner.get(ticker, decision_date)
        return self._store[key]


@dataclass
class FeatureCache:
    """Feature results shared by all runs of one ablation.

    ``inputs`` is the ``inputs_cache`` of ``ScoredWeekSource``. One
    outperformance source and one corrections source per cache (answers are
    keyed by ticker and date only).
    """

    inputs: InputsCache = field(default_factory=dict)
    _outperformance: dict[tuple[str, dt.date], OutperformanceResult | None] = field(
        default_factory=dict
    )
    _corrections: dict[tuple[str, dt.date], CorrectionsResult | None] = field(
        default_factory=dict
    )

    def outperformance(self, source: OutperformanceSource) -> OutperformanceSource:
        return _Memo(source, self._outperformance)

    def corrections(self, source: CorrectionsSource) -> CorrectionsSource:
        return _Memo(source, self._corrections)


AblationBacktest = Callable[[Any, Mapping[str, float], FeatureCache], Trades]


@dataclass(frozen=True)
class AblationRow:
    """One run: its metric values and their deltas versus the baseline."""

    name: str
    weights: Mapping[str, float]
    values: Mapping[str, float | None]
    deltas: Mapping[str, float | None]


@dataclass(frozen=True)
class AblationResult:
    snapshot_id: str
    parameter_set_id: str
    ablated_groups: tuple[str, ...]
    pit_labels: PitLabelSet
    rows: tuple[AblationRow, ...]
    data_range: DateRange | None
    note: str = NOTE


# --- validation -----------------------------------------------------------------


def _check_weights(weights: Mapping[str, float], what: str) -> dict[str, float]:
    unknown = sorted(set(weights) - set(GROUPS))
    if unknown:
        raise AblationInputError(f"{what}: unknown group(s) {unknown}")
    missing = [g for g in GROUPS if g not in weights]
    if missing:
        raise AblationInputError(f"{what}: missing group(s) {missing}")
    for group in GROUPS:
        value = weights[group]
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise AblationInputError(f"{what}: weight of {group} is not a number")
        if not math.isfinite(value) or value < 0:
            raise AblationInputError(
                f"{what}: weight of {group} must be finite and >= 0, got {value!r}"
            )
    if not any(weights[g] > 0 for g in GROUPS):
        raise AblationInputError(f"{what}: all weights are zero")
    return {g: float(weights[g]) for g in GROUPS}


def _check_groups(groups: Sequence[str]) -> tuple[str, ...]:
    if isinstance(groups, str):
        raise AblationInputError("groups must be a sequence of group names")
    unknown = [g for g in groups if g not in GROUPS]
    if unknown:
        raise AblationInputError(f"unknown group(s) {unknown}; known: {list(GROUPS)}")
    if len(set(groups)) != len(groups):
        raise AblationInputError(f"duplicate group(s) in {list(groups)}")
    return tuple(g for g in GROUPS if g in groups)  # fixed order


def ablated_weights(baseline: Mapping[str, float], group: str) -> dict[str, float]:
    """Baseline with only ``group`` set to 0 (no renormalization)."""
    weights = _check_weights(baseline, "baseline weights")
    if group not in GROUPS:
        raise AblationInputError(f"unknown group {group!r}; known: {list(GROUPS)}")
    weights[group] = 0.0
    return _check_weights(weights, f"weights without {group}")


# --- metrics --------------------------------------------------------------------


def metric_values(metrics: BacktestMetrics) -> dict[str, float | None]:
    return {
        "signals": metrics.counts["signals"],
        "executed": metrics.counts["executed"],
        "reach_2r_share": metrics.rates["target_rate"],
        "stop_rate": metrics.rates["stop_rate"],
        "time_exit_rate": metrics.rates["time_exit_rate"],
        "net_r_mean": metrics.r_stats["net_r_mean"],
        "net_r_median": metrics.r_stats["net_r_median"],
        "max_drawdown_r": metrics.drawdown_exposure["max_drawdown_r"],
    }


def _delta(value: float | None, base: float | None) -> float | None:
    if value is None or base is None:
        return None
    return value - base


# --- data through the guard -----------------------------------------------------


def in_sample_range(split: WalkForwardSplit) -> DateRange:
    if not split.folds:
        raise AblationInputError("the split has no folds")
    start = min(f.train.start for f in split.folds)
    end = max(f.validation.end for f in split.folds)
    return DateRange(start, end)


def _read_data(
    split: WalkForwardSplit | None,
    reader: RangeReader[Any] | None,
    audit_sink: AuditSink | None,
    clock: Clock | None,
) -> tuple[Any, DateRange | None]:
    if split is None:
        return None, None
    if reader is None or audit_sink is None or clock is None:
        raise AblationInputError("a split needs reader, audit_sink and clock")
    guard = OosHoldoutGuard.from_split(split, reader, audit_sink, clock)
    rng = in_sample_range(split)
    return guard.read(rng), rng


# --- runner ---------------------------------------------------------------------


def run_ablation(
    backtest: AblationBacktest,
    calendar: TradingCalendar,
    *,
    snapshot_id: str,
    parameter_set_id: str,
    pit_labels: PitLabelSet,
    baseline_weights: Mapping[str, float] = DEFAULT_WEIGHTS,
    groups: Sequence[str] = GROUPS,
    split: WalkForwardSplit | None = None,
    reader: RangeReader[Any] | None = None,
    audit_sink: AuditSink | None = None,
    clock: Clock | None = None,
) -> AblationResult:
    """Baseline plus one run per group in ``groups`` (fixed order)."""
    for name, value in (
        ("snapshot_id", snapshot_id),
        ("parameter_set_id", parameter_set_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise AblationInputError(f"{name} must be a non-empty string")
    baseline = _check_weights(baseline_weights, "baseline weights")
    chosen = _check_groups(groups)
    runs = [(BASELINE, baseline)] + [(g, ablated_weights(baseline, g)) for g in chosen]
    data, data_range = _read_data(split, reader, audit_sink, clock)
    cache = FeatureCache()
    base_values: dict[str, float | None] = {}
    rows: list[AblationRow] = []
    for name, weights in runs:
        trades = backtest(data, weights, cache)
        values = metric_values(compute_backtest_metrics(trades, calendar))
        if name == BASELINE:
            base_values = values
        deltas = {m: _delta(values[m], base_values[m]) for m in METRICS}
        rows.append(AblationRow(name, weights, values, deltas))
    return AblationResult(
        snapshot_id, parameter_set_id, chosen, pit_labels, tuple(rows), data_range
    )


# --- output ---------------------------------------------------------------------


def render_ablation(result: AblationResult) -> str:
    """Deterministic JSON text of the table (sorted keys, no NaN)."""
    rng = result.data_range
    payload = {
        "snapshot_id": result.snapshot_id,
        "parameter_set_id": result.parameter_set_id,
        "ablated_groups": list(result.ablated_groups),
        "pit_labels": [label.name for label in result.pit_labels],
        "note": result.note,
        "data_range": None
        if rng is None
        else [rng.start.isoformat(), rng.end.isoformat()],
        "metrics": list(METRICS),
        "rows": [
            {
                "name": r.name,
                "weights": dict(r.weights),
                "values": dict(r.values),
                "deltas": dict(r.deltas),
            }
            for r in result.rows
        ],
    }
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"


def write_ablation(result: AblationResult, output_dir: Path) -> Path:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / ABLATION_FILE
    path.write_text(render_ablation(result), encoding="utf-8")
    return path
