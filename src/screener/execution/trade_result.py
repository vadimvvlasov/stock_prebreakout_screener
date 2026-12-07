"""Realized trade result after costs and dividends (task 50, spec 15.4, 15.5, ADR-022).

Inputs are the ``TradeEntries`` of #48, the ``TradeSimulation`` of #49, the
entry session date per signal (``entry_date``, shaped ``(signals,)``, holding
``datetime.date``) and one sequence of ``DividendEvent`` per signal (empty
means no dividends). Costs come from an ``ExecutionModel``.

Per ``closed`` signal, all per share, with ``s`` the slippage rate and ``c``
the commission rate of the model:

* ``entry_fill = entry * (1 + s)`` and ``exit_fill = exit_price * (1 - s)``:
  slippage is adverse on every fill (open gap, level or time-exit close).
  Costs never move the stop or the target, and the triggers of ADR-021 use the
  raw prices;
* ``commission = c * (entry_fill + exit_fill)`` (rate on fill notional, per
  side);
* ``gross_pnl = exit_price - entry``;
* ``dividends``: sum of the events with ``entry_date < ex_date <= exit_date``;
* ``net_pnl = exit_fill - entry_fill + dividends - commission``;
* ``net_return = net_pnl / entry_fill``;
* ``gross_r = gross_pnl / risk`` and ``net_r = net_pnl / risk``, where
  ``risk`` is the #48 R (``entry - stop``, before costs), never recomputed.

``not_entered``, ``open`` and ``missing_bar`` signals keep their #49 status
and get NaN in every value field. Signals are kept in input order, never
dropped. Inputs are not mutated and no clock, file or network is read.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from screener.domain.enums import SimulationStatus
from screener.execution.dividends import (
    DividendEvent,
    dividends_in_window,
    validate_dividend_events,
)
from screener.execution.execution_model import (
    DEFAULT_EXECUTION_MODEL,
    ExecutionModel,
)
from screener.execution.trade_entry import ObjectArray, TradeEntries
from screener.execution.trade_simulator import TradeSimulation
from screener.features.base_windows import FloatArray

VALUE_FIELDS = (
    "entry_fill",
    "exit_fill",
    "commission",
    "dividends",
    "gross_pnl",
    "net_pnl",
    "net_return",
    "gross_r",
    "net_r",
)


@dataclass(frozen=True)
class TradeResults:
    """Per signal, all shaped ``(signals,)``, in input order; values per share.

    ``status`` and ``outcome`` are copies of the #49 fields. ``model_version``
    is the ``version`` of the ``ExecutionModel`` that produced the values.
    """

    status: ObjectArray
    outcome: ObjectArray
    entry_fill: FloatArray
    exit_fill: FloatArray
    commission: FloatArray
    dividends: FloatArray
    gross_pnl: FloatArray
    net_pnl: FloatArray
    net_return: FloatArray
    gross_r: FloatArray
    net_r: FloatArray
    model_version: str


@dataclass(frozen=True)
class ClosedTradeValues:
    """Per-share values of one closed trade."""

    entry_fill: float
    exit_fill: float
    commission: float
    dividends: float
    gross_pnl: float
    net_pnl: float
    net_return: float
    gross_r: float
    net_r: float


def closed_trade_values(
    entry: float,
    risk: float,
    exit_price: float,
    dividends: float,
    model: ExecutionModel,
) -> ClosedTradeValues:
    """Costs, P&L and R of one closed trade (formulas of ADR-022)."""
    s = model.slippage_rate
    entry_fill = entry * (1.0 + s)
    exit_fill = exit_price * (1.0 - s)
    commission = model.commission_rate * (entry_fill + exit_fill)
    gross_pnl = exit_price - entry
    net_pnl = exit_fill - entry_fill + dividends - commission
    return ClosedTradeValues(
        entry_fill=entry_fill,
        exit_fill=exit_fill,
        commission=commission,
        dividends=dividends,
        gross_pnl=gross_pnl,
        net_pnl=net_pnl,
        net_return=net_pnl / entry_fill,
        gross_r=gross_pnl / risk,
        net_r=net_pnl / risk,
    )


def _validate_lengths(
    entries: TradeEntries,
    simulation: TradeSimulation,
    entry_date: np.ndarray,
    dividends: Sequence[Sequence[DividendEvent]],
) -> int:
    if entry_date.ndim != 1:
        raise ValueError(f"entry_date must be 1-D (signals,), got {entry_date.ndim}-D")
    n = entry_date.shape[0]
    arrays = {
        "entries.status": entries.status,
        "entries.entry": entries.entry,
        "entries.risk": entries.risk,
        "simulation.status": simulation.status,
        "simulation.outcome": simulation.outcome,
        "simulation.exit_date": simulation.exit_date,
        "simulation.exit_price": simulation.exit_price,
    }
    for name, arr in arrays.items():
        shape = np.shape(arr)
        if shape != (n,):
            raise ValueError(f"shape mismatch: {name} {shape}, entry_date ({n},)")
    if len(dividends) != n:
        raise ValueError(f"shape mismatch: dividends {len(dividends)}, entry_date {n}")
    return n


def _positive(name: str, i: int, value: float) -> float:
    value = float(value)
    if not (math.isfinite(value) and value > 0):
        raise ValueError(
            f"signal {i}: closed trade needs finite {name} > 0, got {value!r}"
        )
    return value


def _date(name: str, i: int, value: object) -> dt.date:
    if not isinstance(value, dt.date):
        raise TypeError(f"signal {i}: closed trade needs a {name} date, got {value!r}")
    return value


def compute_trade_results(
    entries: TradeEntries,
    simulation: TradeSimulation,
    entry_date: Sequence[dt.date] | ObjectArray,
    dividends: Sequence[Sequence[DividendEvent]],
    *,
    model: ExecutionModel = DEFAULT_EXECUTION_MODEL,
) -> TradeResults:
    """Per-share result after costs and dividends; NaN for non-closed signals."""
    entry_date = np.asarray(entry_date, dtype=object)
    n = _validate_lengths(entries, simulation, entry_date, dividends)
    for events in dividends:
        validate_dividend_events(events)

    values = {name: np.full(n, np.nan, dtype=np.float64) for name in VALUE_FIELDS}
    for i in range(n):
        if simulation.status[i] != SimulationStatus.CLOSED:
            continue
        entry = _positive("entry", i, entries.entry[i])
        risk = _positive("risk", i, entries.risk[i])
        exit_price = _positive("exit_price", i, simulation.exit_price[i])
        cash = dividends_in_window(
            dividends[i],
            _date("entry_date", i, entry_date[i]),
            _date("exit_date", i, simulation.exit_date[i]),
        )
        trade = closed_trade_values(entry, risk, exit_price, cash, model)
        for name in VALUE_FIELDS:
            values[name][i] = getattr(trade, name)

    return TradeResults(
        status=np.array(simulation.status, dtype=object, copy=True),
        outcome=np.array(simulation.outcome, dtype=object, copy=True),
        model_version=model.version,
        **values,
    )
