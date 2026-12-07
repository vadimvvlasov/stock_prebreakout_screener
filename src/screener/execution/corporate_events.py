"""Corporate events of one trade for the simulator (task 51, ADR-023).

The simulator takes events as input and never reads the store. Building them
from the corporate-actions store is #204; merger and delisting rows in the
store are #106.

An event counts for a trade when ``entry_date < date <= horizon_end_date``
(the window of the ADR-022 dividends): a date on the entry date is ignored, a
date on the horizon end counts. Two events of one kind on one date for one
signal are an error.

Which events stop the walk (ADR-023):

* ``split``: no effect on a ``split_adjusted`` panel; on a raw panel the bars
  from the ex-date on are on another price basis, so the walk stops there;
* ``cash_merger``, ``stock_merger``, ``delisting``: the store has no terms or
  final price for them, so the walk stops on the event date.

The bars on or after the stopping date are never read.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from numbers import Real

from screener.domain.enums import AdjustmentMode


class EventKind(StrEnum):
    SPLIT = "split"
    CASH_MERGER = "cash_merger"
    STOCK_MERGER = "stock_merger"
    DELISTING = "delisting"


@dataclass(frozen=True)
class CorporateEvent:
    """One event on ``date``; ``ratio`` (new shares per old) only for splits."""

    kind: EventKind
    date: dt.date
    ratio: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, EventKind):
            raise TypeError(f"kind must be an EventKind, got {self.kind!r}")
        if not isinstance(self.date, dt.date):
            raise TypeError(f"date must be a datetime.date, got {self.date!r}")
        if self.kind == EventKind.SPLIT:
            r = self.ratio
            if isinstance(r, bool) or not isinstance(r, Real):
                raise TypeError(f"split ratio must be a number, got {r!r}")
            if not math.isfinite(r) or r <= 0:
                raise ValueError(f"split ratio must be finite and > 0, got {r!r}")
        elif self.ratio is not None:
            raise ValueError(f"{self.kind.value} event takes no ratio")


def validate_events(events: Sequence[CorporateEvent]) -> None:
    """Raise for a non-event item or two events of one kind on one date."""
    seen: set[tuple[EventKind, dt.date]] = set()
    for event in events:
        if not isinstance(event, CorporateEvent):
            raise TypeError(f"expected a CorporateEvent, got {event!r}")
        key = (event.kind, event.date)
        if key in seen:
            raise ValueError(f"duplicate {event.kind.value} event on {event.date}")
        seen.add(key)


def stop_date(
    events: Sequence[CorporateEvent],
    entry_date: dt.date,
    horizon_end: dt.date,
    mode: AdjustmentMode,
) -> dt.date | None:
    """Earliest date in the window whose bars cannot be read, or None."""
    dates = [
        e.date
        for e in events
        if entry_date < e.date <= horizon_end
        and (e.kind != EventKind.SPLIT or mode != AdjustmentMode.SPLIT_ADJUSTED)
    ]
    return min(dates) if dates else None
