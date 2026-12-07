"""Daily walk-forward trade simulator (task 49, spec 15.3-15.5, ADR-021).

Input is the ``TradeEntries`` of #48, two int arrays shaped ``(signals,)``
(``ticker_idx``: row of the ticker in the panel, ``entry_day_idx``: column of
the entry session in the panel) and the split-adjusted daily ``Panel``. Building
these inputs from the candidate-state panel is #197.

Observation window per entered trade:

* ``entry_date = panel.dates[entry_day_idx]``;
* ``horizon_end_date = entry_date + horizon_weeks * 7`` calendar days
  (``DEFAULT_HORIZON_WEEKS = 12``, so 84 days);
* the sessions checked are the panel columns with
  ``entry_date < date <= horizon_end_date``. The entry-day bar is never checked.

Exit rule for one session, first match wins (``bar_exit``, ADR-021):

1. ``open <= stop``: ``stop`` at the **open** (gap through the stop);
2. ``open >= target``: ``target`` at the **open** (gap through the target);
3. ``low <= stop`` (also when ``high >= target`` on the same bar): ``stop`` at
   the stop level (same-bar collision resolves to stop first);
4. ``high >= target``: ``target`` at the target level.

Equality counts as a hit. Stop and target are the #48 values and are never
moved. No slippage or commission is applied here; costs and dividends are
applied to the result by ``trade_result`` (#50, ADR-022).

Status per signal (``SimulationStatus``):

* ``not_entered``: the #48 status is not ``entered``. Kept, never dropped;
* ``unresolved`` (ADR-023, Q16): the trade cannot be priced from the data.
  Causes: a session in the horizon, before any exit, has an open, high, low or
  close that is NaN, infinite or ``<= 0`` (the walk stops there and
  ``exit_day_idx`` and ``exit_date`` point to that session; the bar is never
  skipped or filled); the panel extends past the horizon but holds no session
  inside it; or a corporate event of ``corporate_events`` (merger, delisting,
  split on a raw panel) stops the walk before any exit (bars on or after the
  event date are not read; no exit day or date). Outcome and exit price stay
  empty;
* ``closed``: a stop or target hit, or no hit while the panel has a date
  ``>= horizon_end_date``. The latter is ``time_exit`` with ``exit_date`` = the
  last horizon session and ``exit_price`` = the close of that session
  (ADR-022, Q15). A time exit stays ``time_exit`` whatever the sign of its
  P&L;
* ``open``: no exit and the panel ends before ``horizon_end_date``.

Empty fields: ``outcome`` None, ``exit_day_idx`` ``NO_DAY`` (-1), ``exit_date``
None, ``exit_price`` NaN; ``horizon_end_date`` is None only for
``not_entered``. ``outcome`` is set only for ``closed``.

The simulation reads only the panel columns: no clock, file or network. Inputs
are not mutated. Appending sessions after a closed trade's exit does not change
its result (no look-ahead).
"""

from __future__ import annotations

import bisect
import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from screener.data.panel_loader import Panel
from screener.domain.enums import (
    AdjustmentMode,
    EntryStatus,
    SimulationStatus,
    TradeOutcome,
)
from screener.execution.corporate_events import (
    CorporateEvent,
    stop_date,
    validate_events,
)
from screener.execution.trade_entry import ObjectArray, TradeEntries
from screener.features.base_windows import FloatArray, IntArray

DEFAULT_HORIZON_WEEKS = 12
DAYS_PER_WEEK = 7
NO_DAY = -1


@dataclass(frozen=True)
class TradeSimulation:
    """Per signal, all shaped ``(signals,)``, in input order.

    ``status`` holds ``SimulationStatus``; ``outcome`` holds ``TradeOutcome`` or
    None; ``exit_date`` and ``horizon_end_date`` hold ``datetime.date`` or None.
    """

    status: ObjectArray
    outcome: ObjectArray
    exit_day_idx: IntArray
    exit_date: ObjectArray
    exit_price: FloatArray
    horizon_end_date: ObjectArray


@dataclass(frozen=True)
class BarExit:
    outcome: TradeOutcome
    price: float


@dataclass(frozen=True)
class TradeResult:
    """Result of one trade walk."""

    status: SimulationStatus
    outcome: TradeOutcome | None = None
    exit_day_idx: int = NO_DAY
    exit_price: float = float("nan")


def bar_exit(
    open_: float, high: float, low: float, stop: float, target: float
) -> BarExit | None:
    """Exit on one daily bar, or None. Rule order of ADR-021; equality hits."""
    if open_ <= stop:
        return BarExit(TradeOutcome.STOP, open_)
    if open_ >= target:
        return BarExit(TradeOutcome.TARGET, open_)
    if low <= stop:
        return BarExit(TradeOutcome.STOP, stop)
    if high >= target:
        return BarExit(TradeOutcome.TARGET, target)
    return None


def bar_is_valid(open_: float, high: float, low: float, close: float) -> bool:
    """True when every price is finite and > 0."""
    return all(np.isfinite(v) and v > 0 for v in (open_, high, low, close))


def walk_trade(
    panel: Panel,
    row: int,
    entry_day: int,
    stop: float,
    target: float,
    horizon_end: dt.date,
    event_stop: dt.date | None = None,
) -> TradeResult:
    """Walk one entered trade from the session after ``entry_day``.

    ``event_stop`` (ADR-023): bars on or after this date are not read; a trade
    with no exit before it is ``unresolved`` once the panel reaches that date.
    """
    last_in_horizon = bisect.bisect_right(panel.dates, horizon_end) - 1
    if event_stop is not None:
        last_in_horizon = min(
            last_in_horizon, bisect.bisect_left(panel.dates, event_stop) - 1
        )
    for day in range(entry_day + 1, last_in_horizon + 1):
        bar = (
            float(panel.open[row, day]),
            float(panel.high[row, day]),
            float(panel.low[row, day]),
            float(panel.close[row, day]),
        )
        if not bar_is_valid(*bar):
            return TradeResult(SimulationStatus.UNRESOLVED, exit_day_idx=day)
        hit = bar_exit(bar[0], bar[1], bar[2], stop, target)
        if hit is not None:
            return TradeResult(
                SimulationStatus.CLOSED, hit.outcome, day, float(hit.price)
            )
    if panel.dates[-1] < horizon_end and (
        event_stop is None or panel.dates[-1] < event_stop
    ):
        return TradeResult(SimulationStatus.OPEN)
    if event_stop is not None:
        return TradeResult(SimulationStatus.UNRESOLVED)
    if last_in_horizon <= entry_day:
        return TradeResult(SimulationStatus.UNRESOLVED)
    # The last horizon bar passed bar_is_valid, so its close is finite and > 0.
    return TradeResult(
        SimulationStatus.CLOSED,
        TradeOutcome.TIME_EXIT,
        last_in_horizon,
        float(panel.close[row, last_in_horizon]),
    )


def _int_array(name: str, values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D (signals,), got {arr.ndim}-D")
    if arr.dtype == np.bool_ or not np.issubdtype(arr.dtype, np.integer):
        raise ValueError(f"{name} must hold integers, got {arr.dtype}")
    return arr.astype(np.int64)


def _validate_horizon(horizon_weeks: int) -> None:
    if (
        isinstance(horizon_weeks, bool)
        or not isinstance(horizon_weeks, (int, np.integer))
        or horizon_weeks <= 0
    ):
        raise ValueError(f"horizon_weeks must be an int > 0, got {horizon_weeks!r}")


def _validate_panel(panel: Panel) -> None:
    if panel.mode not in (AdjustmentMode.SPLIT_ADJUSTED, AdjustmentMode.RAW):
        raise ValueError(f"panel mode must be split_adjusted or raw, got {panel.mode}")
    shape = (len(panel.tickers), len(panel.dates))
    for name in ("open", "high", "low", "close"):
        if np.shape(getattr(panel, name)) != shape:
            raise ValueError(f"panel {name} shape must be {shape}")


def _validate_signals(
    entries: TradeEntries,
    ticker_idx: np.ndarray,
    entry_day_idx: np.ndarray,
    panel: Panel,
) -> None:
    n = ticker_idx.shape[0]
    if entry_day_idx.shape[0] != n:
        raise ValueError(
            f"shape mismatch: entry_day_idx {entry_day_idx.shape}, "
            f"ticker_idx {ticker_idx.shape}"
        )
    for name in ("status", "stop", "target"):
        arr = np.asarray(getattr(entries, name))
        if arr.shape != (n,):
            raise ValueError(f"shape mismatch: entries.{name} {arr.shape}, ({n},)")
    if np.any((ticker_idx < 0) | (ticker_idx >= len(panel.tickers))):
        raise ValueError("ticker_idx out of range of the panel tickers")
    if np.any((entry_day_idx < 0) | (entry_day_idx >= len(panel.dates))):
        raise ValueError("entry_day_idx out of range of the panel dates")


def _entered_levels(entries: TradeEntries, i: int) -> tuple[float, float]:
    stop = float(entries.stop[i])
    target = float(entries.target[i])
    if not (np.isfinite(stop) and np.isfinite(target) and 0 < stop < target):
        raise ValueError(
            f"signal {i}: entered trade needs finite 0 < stop < target, "
            f"got stop {stop!r}, target {target!r}"
        )
    return stop, target


def simulate_trades(
    entries: TradeEntries,
    ticker_idx: IntArray,
    entry_day_idx: IntArray,
    panel: Panel,
    *,
    horizon_weeks: int = DEFAULT_HORIZON_WEEKS,
    events: Sequence[Sequence[CorporateEvent]] | None = None,
) -> TradeSimulation:
    """Walk every entered trade forward on daily bars; one result per signal.

    ``events`` holds one sequence of corporate events per signal (None: none).
    A raw panel is accepted only so that a split in the window can be marked
    ``unresolved`` (ADR-023); prices are never adjusted here.
    """
    ticker_idx = _int_array("ticker_idx", ticker_idx)
    entry_day_idx = _int_array("entry_day_idx", entry_day_idx)
    _validate_horizon(horizon_weeks)
    _validate_panel(panel)
    _validate_signals(entries, ticker_idx, entry_day_idx, panel)

    n = ticker_idx.shape[0]
    if events is None:
        events = [()] * n
    if len(events) != n:
        raise ValueError(f"shape mismatch: events {len(events)}, ticker_idx ({n},)")
    for signal_events in events:
        validate_events(signal_events)
    horizon = dt.timedelta(days=int(horizon_weeks) * DAYS_PER_WEEK)
    status = np.empty(n, dtype=object)
    outcome = np.full(n, None, dtype=object)
    exit_day_idx = np.full(n, NO_DAY, dtype=np.int64)
    exit_date = np.full(n, None, dtype=object)
    exit_price = np.full(n, np.nan, dtype=np.float64)
    horizon_end_date = np.full(n, None, dtype=object)

    for i in range(n):
        if entries.status[i] != EntryStatus.ENTERED:
            status[i] = SimulationStatus.NOT_ENTERED
            continue
        stop, target = _entered_levels(entries, i)
        entry_day = int(entry_day_idx[i])
        horizon_end = panel.dates[entry_day] + horizon
        entry_date = panel.dates[entry_day]
        event_stop = stop_date(events[i], entry_date, horizon_end, panel.mode)
        result = walk_trade(
            panel, int(ticker_idx[i]), entry_day, stop, target, horizon_end, event_stop
        )
        status[i] = result.status
        outcome[i] = result.outcome
        exit_day_idx[i] = result.exit_day_idx
        if result.exit_day_idx != NO_DAY:
            exit_date[i] = panel.dates[result.exit_day_idx]
        exit_price[i] = result.exit_price
        horizon_end_date[i] = horizon_end

    return TradeSimulation(
        status=status,
        outcome=outcome,
        exit_day_idx=exit_day_idx,
        exit_date=exit_date,
        exit_price=exit_price,
        horizon_end_date=horizon_end_date,
    )
