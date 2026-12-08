"""Query objects for listing runs, candidates and trades (ADR-035).

Sort fields are closed enums: storage maps each member to a fixed column, so
no user text ever reaches SQL as a name.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from screener.services.models import JobStatus
from screener.services.results import ResultState

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
DEFAULT_STATES = frozenset({ResultState.PRE_BREAKOUT, ResultState.BREAKOUT_WATCH})


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


class CandidateSort(StrEnum):
    """ADR-016 allowlist. ``score`` sorts by ``score_total``."""

    SCORE = "score"
    TICKER = "ticker"
    DISTANCE_TO_RESISTANCE = "distance_to_resistance"
    BASE_WEEKS = "base_weeks"
    BASE_DEPTH = "base_depth"
    POSITION = "position"
    DOLLAR_VOLUME_20D = "dollar_volume_20d"


class TradeSort(StrEnum):
    """ADR-035 allowlist. ``r_multiple`` sorts by ``net_r``."""

    SIGNAL_DATE = "signal_date"
    TICKER = "ticker"
    R_MULTIPLE = "r_multiple"
    ENTRY_DATE = "entry_date"
    EXIT_DATE = "exit_date"


@dataclass(frozen=True)
class PageRequest:
    limit: int = DEFAULT_LIMIT
    cursor: str | None = None


@dataclass(frozen=True)
class Page[T]:
    items: tuple[T, ...]
    limit: int
    next_cursor: str | None

    @property
    def has_more(self) -> bool:
        return self.next_cursor is not None


@dataclass(frozen=True)
class RunListQuery:
    status: JobStatus | None = None


@dataclass(frozen=True)
class CandidateQuery:
    states: frozenset[ResultState] = DEFAULT_STATES
    q: str | None = None
    sector: str | None = None
    min_score: float | None = None
    sort_by: CandidateSort = CandidateSort.SCORE
    sort_order: SortOrder = SortOrder.DESC


@dataclass(frozen=True)
class TradeQuery:
    sort_by: TradeSort = TradeSort.SIGNAL_DATE
    sort_order: SortOrder = SortOrder.ASC


# A keyset position: the last row's sort value (``None`` for a null) and its id.
type SortValue = str | int | float | date | None
