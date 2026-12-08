"""Backtest runner: panel to ``trades.parquet`` (task 52, ADR-020..023).

Orchestration only; no rule is recomputed. In order:

1. ``candidate_states_from_panel``: states, scores and confirmation for every
   ticker and session (day t uses data up to t, so one pass over the panel
   equals evaluating each decision date separately);
2. ``signal_inputs`` (#197): the first confirmation of each ticker and its
   entry inputs;
3. ``compute_trade_entries`` (#48), ``simulate_trades`` (#49, #51) and
   ``compute_trade_results`` (#50) for the signals that have an entry session;
4. ``write_trades``: one row per signal, none dropped.

A signal on the last panel date has no entry session: ``entry_status`` is
``pending``; ``simulation_status``, entry date, levels and results are null.
``dividends`` and ``events`` map a ticker to its dividend and corporate event
sequences; None means not checked (``dividends_checked`` and ``events_checked``
are False), a mapping means checked (a missing ticker has none).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.execution.corporate_events import CorporateEvent
from screener.execution.dividends import DividendEvent
from screener.execution.entry_inputs import SignalInputs, signal_inputs
from screener.execution.execution_model import DEFAULT_EXECUTION_MODEL, ExecutionModel
from screener.execution.trade_entry import TradeEntries, compute_trade_entries
from screener.execution.trade_result import (
    VALUE_FIELDS,
    TradeResults,
    compute_trade_results,
)
from screener.execution.trade_simulator import (
    DEFAULT_HORIZON_WEEKS,
    TradeSimulation,
    simulate_trades,
)
from screener.execution.trades_table import PENDING, write_trades
from screener.features.score import DEFAULT_WEIGHTS
from screener.features.score_panel import CorrectionsSource, OutperformanceSource
from screener.filters.candidate_state_panel import (
    WeeklyCandidateSource,
    candidate_states_from_panel,
)


def _require_id(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    return value


def _rows(
    signals: SignalInputs,
    daily: Panel,
    entries: TradeEntries,
    simulation: TradeSimulation,
    results: TradeResults,
    ids: dict[str, Any],
) -> list[dict[str, Any]]:
    slot = {int(i): k for k, i in enumerate(np.flatnonzero(~signals.pending))}
    rows = []
    for i, ticker in enumerate(signals.tickers):
        row: dict[str, Any] = {
            "ticker": ticker,
            "signal_date": daily.dates[int(signals.signal_day_idx[i])],
            "signal_close": signals.signal_close[i],
            "resistance": signals.resistance[i],
            "weekly_atr": signals.weekly_atr[i],
            "score": signals.score[i],
            **ids,
        }
        rows.append(row)
        if i not in slot:
            row["entry_status"] = PENDING
            continue
        k = slot[i]
        row["entry_date"] = daily.dates[int(signals.entry_day_idx[i])]
        row["entry_status"] = entries.status[k]
        row["simulation_status"] = simulation.status[k]
        row["outcome"] = simulation.outcome[k]
        row["exit_date"] = simulation.exit_date[k]
        row["exit_price"] = simulation.exit_price[k]
        for name in ("entry", "stop", "risk", "target"):
            row[name] = getattr(entries, name)[k]
        for name in VALUE_FIELDS:
            row[name] = getattr(results, name)[k]
    return rows


def run_backtest(
    weekly: WeeklyPanel,
    daily: Panel,
    source: WeeklyCandidateSource,
    output_dir: Path,
    *,
    snapshot_id: str,
    parameter_set_id: str,
    rule_version: str,
    outperformance: OutperformanceSource | None = None,
    corrections: CorrectionsSource | None = None,
    model: ExecutionModel = DEFAULT_EXECUTION_MODEL,
    horizon_weeks: int = DEFAULT_HORIZON_WEEKS,
    dividends: Mapping[str, Sequence[DividendEvent]] | None = None,
    events: Mapping[str, Sequence[CorporateEvent]] | None = None,
    weights: Mapping[str, float] = DEFAULT_WEIGHTS,
) -> Path:
    """Run the pipeline over the panels and write ``trades.parquet``.

    ``weights`` set the reported score. The window the score is computed on is
    chosen by ``source``, which carries its own weights; callers that change
    weights (feature ablation, ADR-029) must give both the same mapping.
    """
    ids = {
        "snapshot_id": _require_id("snapshot_id", snapshot_id),
        "parameter_set_id": _require_id("parameter_set_id", parameter_set_id),
        "rule_version": _require_id("rule_version", rule_version),
    }
    candidates = candidate_states_from_panel(
        weekly,
        daily,
        source,
        outperformance=outperformance,
        corrections=corrections,
        weights=weights,
    )
    signals = signal_inputs(candidates, weekly, daily)
    keep = ~signals.pending
    entries = compute_trade_entries(
        signals.signal_close[keep],
        signals.resistance[keep],
        signals.weekly_atr[keep],
        signals.entry_open[keep],
    )
    tickers = [t for t, k in zip(signals.tickers, keep, strict=True) if k]
    entry_idx = signals.entry_day_idx[keep]
    simulation = simulate_trades(
        entries,
        signals.daily_row[keep],
        entry_idx,
        daily,
        horizon_weeks=horizon_weeks,
        events=None if events is None else [events.get(t, ()) for t in tickers],
    )
    entry_dates = np.array([daily.dates[int(d)] for d in entry_idx], dtype=object)
    cash = (
        [()] * len(tickers)
        if dividends is None
        else [dividends.get(t, ()) for t in tickers]
    )
    results = compute_trade_results(entries, simulation, entry_dates, cash, model=model)
    ids |= {
        "execution_model_version": results.model_version,
        "dividends_checked": dividends is not None,
        "events_checked": events is not None,
    }
    rows = _rows(signals, daily, entries, simulation, results, ids)
    return write_trades(rows, output_dir)
