"""Dividend events and the holding-window rule (task 50, spec 15.5, ADR-022).

A ``DividendEvent`` is one cash dividend per share with its ex-date, already in
the same split-adjustment basis as the ``split_adjusted`` panel (building the
events from the corporate-actions store is #201). Dividends are never applied
to prices; they are added as cash to the trade result.

A dividend counts for a trade when ``entry_date < ex_date <= exit_date``:

* ex-date on the entry date: not counted (the share is bought on the ex-date);
* ex-date on the exit date: counted (the share was held at the previous
  close), whatever the exit type;
* several counted events are summed. No reinvestment, no tax or withholding.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass
from numbers import Real


@dataclass(frozen=True)
class DividendEvent:
    """One cash dividend per share; ``amount`` is finite and > 0."""

    ex_date: dt.date
    amount: float

    def __post_init__(self) -> None:
        if not isinstance(self.ex_date, dt.date):
            raise TypeError(f"ex_date must be a datetime.date, got {self.ex_date!r}")
        amount = self.amount
        if isinstance(amount, bool) or not isinstance(amount, Real):
            raise TypeError(f"dividend amount must be a number, got {amount!r}")
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError(f"dividend amount must be finite and > 0, got {amount!r}")


def validate_dividend_events(events: Sequence[DividendEvent]) -> None:
    """Raise ``ValueError`` for a non-event item or a repeated ex-date."""
    seen: set[dt.date] = set()
    for event in events:
        if not isinstance(event, DividendEvent):
            raise TypeError(f"expected a DividendEvent, got {event!r}")
        if event.ex_date in seen:
            raise ValueError(f"duplicate dividend ex_date {event.ex_date}")
        seen.add(event.ex_date)


def dividends_in_window(
    events: Sequence[DividendEvent], entry_date: dt.date, exit_date: dt.date
) -> float:
    """Sum of the amounts with ``entry_date < ex_date <= exit_date``."""
    return float(sum(e.amount for e in events if entry_date < e.ex_date <= exit_date))
