"""Entry inputs of the confirmed signals, built from the panels (task 52, #197).

One signal is the first confirmation of a ticker
(``PanelCandidateStates.states.confirmed_day_idx``). The signal session is the
last session of the confirming week ``w`` (``weekly.week_end[w]``). Per signal:

* ``signal_close = weekly.close[:, w]``;
* ``resistance = confirmation.weekly_resistance[:, w]`` and
  ``weekly_atr = confirmation.weekly_atr[:, w]`` (the values the confirmation
  used);
* entry session: the next date of ``daily.dates`` after the signal session, and
  ``entry_open`` the daily open there. A signal on the last panel date has no
  entry session yet: ``entry_day_idx`` is ``NO_DAY`` (pending).

Nothing is recomputed; this only looks values up.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from screener.data.panel_loader import Panel
from screener.data.weekly_resampler import WeeklyPanel
from screener.execution.trade_simulator import NO_DAY
from screener.features.base_windows import UNAVAILABLE, FloatArray, IntArray
from screener.filters.candidate_state_panel import PanelCandidateStates


@dataclass(frozen=True)
class SignalInputs:
    """One element per signal, in weekly-ticker order; all shaped ``(signals,)``.

    ``daily_row`` is the ticker's row in the daily panel, ``signal_day_idx`` the
    signal session column, ``entry_day_idx`` the entry session column or
    ``NO_DAY`` when pending. ``entry_open`` is NaN when pending.
    """

    tickers: tuple[str, ...]
    daily_row: IntArray
    signal_day_idx: IntArray
    entry_day_idx: IntArray
    signal_close: FloatArray
    resistance: FloatArray
    weekly_atr: FloatArray
    entry_open: FloatArray
    score: FloatArray

    @property
    def pending(self) -> np.ndarray:
        return self.entry_day_idx == NO_DAY


def signal_inputs(
    candidates: PanelCandidateStates, weekly: WeeklyPanel, daily: Panel
) -> SignalInputs:
    """Entry inputs of the first confirmation of every confirmed ticker."""
    week_of = {end: w for w, end in enumerate(weekly.week_end)}
    daily_row = {t: r for r, t in enumerate(daily.tickers)}
    confirmed = candidates.states.confirmed_day_idx
    n_days = len(daily.dates)

    rows: list[int] = []
    signal_day: list[int] = []
    entry_day: list[int] = []
    week: list[int] = []
    for row in range(len(candidates.tickers)):
        day = int(confirmed[row])
        if day == UNAVAILABLE:
            continue
        signal_date = daily.dates[day]
        if signal_date not in week_of:
            raise ValueError(
                f"{candidates.tickers[row]}: signal date {signal_date} is not "
                "a week end of the weekly panel"
            )
        rows.append(row)
        signal_day.append(day)
        entry_day.append(day + 1 if day + 1 < n_days else NO_DAY)
        week.append(week_of[signal_date])

    r = np.array(rows, dtype=np.int64)
    w = np.array(week, dtype=np.int64)
    d = np.array(signal_day, dtype=np.int64)
    e = np.array(entry_day, dtype=np.int64)
    tickers = tuple(candidates.tickers[i] for i in rows)
    d_row = np.array([daily_row[t] for t in tickers], dtype=np.int64)
    entry_open = np.full(len(rows), np.nan, dtype=np.float64)
    has_entry = e != NO_DAY
    entry_open[has_entry] = daily.open[d_row[has_entry], e[has_entry]]
    return SignalInputs(
        tickers=tickers,
        daily_row=d_row,
        signal_day_idx=d,
        entry_day_idx=e,
        signal_close=weekly.close[r, w].astype(np.float64),
        resistance=candidates.confirmation.weekly_resistance[r, w],
        weekly_atr=candidates.confirmation.weekly_atr[r, w],
        entry_open=entry_open,
        score=candidates.scores.total[r, d],
    )
